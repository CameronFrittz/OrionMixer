"""Simulated AFX rack: the same API as Antelope-Ctl's /api/afx/memorycat-test*
endpoints (webui/afx_test.py), with chain edits validated by the vendor's
own antelope.afx rules. 32 AFX channels x 8 slots; a slot is (type, instance)
and (0, 0) is empty. Only Memory Cat (type 73) has decoded parameters.
"""
import math
import threading

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt

from . import ensure_vendor_on_path, vendor_root

N_CHANNELS = 32
MEMORY_CAT = 73
MC_DEFAULTS = dict(blend=50, level=80, feedback=30, chrs_vibr=0, depth=40,
                   delay=35, lpf_fc=60, size=0)


class ChainChange(BaseModel):
    channel: StrictInt = 0
    operation: str
    slot: StrictInt
    source: StrictInt | None = None
    effect_id: str = "memory_brigade"


class LinkChange(BaseModel):
    pair: StrictInt
    enabled: bool


class ParameterChange(BaseModel):
    channel: StrictInt = 0
    instance: StrictInt
    values: dict[str, StrictInt]


def _bad(msg):
    return JSONResponse({"ok": False, "error": msg}, status_code=400)


class MockRack:
    def __init__(self):
        ensure_vendor_on_path()
        import json

        from antelope import afx
        from antelope.catalog import load_catalog
        from webui.afx_catalog import effect_choices

        profiles = vendor_root() / "profiles"
        self.afx = afx
        self.profile = json.loads((profiles / "orion_studio_sc.json").read_text(encoding="utf-8"))
        self._catalog = load_catalog(str(profiles / "afx_effects.json"))
        self._effect_choices = effect_choices
        self.lock = threading.Lock()
        self.chains = {c: [(0, 0)] * 8 for c in range(N_CHANNELS)}
        self.links = [False] * 16
        self.params: dict[int, dict] = {}
        self.on_unload = []      # callbacks (type, instance) for copies that left the rack
        self._dynamics: set | None = None      # type ids of compressors etc. (meters_raw)
        # something to look at: Memory Cat on AFX 1, a De-Esser on AFX 3, and an
        # effect we can't load (PowerGate, loaded by Antelope's software) on AFX 5
        self.chains[0] = [(MEMORY_CAT, 0)] + [(0, 0)] * 7
        self.params[0] = dict(MC_DEFAULTS)
        self.chains[2] = [(27, 0)] + [(0, 0)] * 7
        self.chains[4] = [(39, 0)] + [(0, 0)] * 7

    # looked up on every use: afx_ext's experimental switch can widen the set
    @property
    def effects(self):
        return self.afx.load_effects(self.profile)

    @property
    def choices(self):
        return self._effect_choices(self._catalog, "orion_studio_sc.json", self.profile)

    def state(self):
        with self.lock:
            choices = self.choices
            return {
                "available": True, "experimental": True, "online": True, "mock": True,
                "channels": {str(c): [{"type": t, "instance": i} for t, i in chain]
                             for c, chain in self.chains.items()},
                "allowed_channels": list(range(N_CHANNELS)),
                "parameters": {str(i): dict(v) for i, v in self.params.items()},
                "parameter_sources": {str(i): "readback" for i in self.params},
                "parameter_read_errors": {},
                "writes_enabled": True,
                "links": list(self.links), "link_readback": True,
                "effects": choices,
            }

    def _allocate(self, effect_id, reserved):
        spec = self.effects[effect_id]
        used = {i for chain in self.chains.values() for t, i in chain if t == spec["type_id"]}
        free = [i for i in spec["instance_indices"] if i not in used and i not in reserved]
        if not free:
            raise RuntimeError("The device reports no remaining instances of this effect")
        return free[0]

    def change_chain(self, c: ChainChange):
        self.afx.test_channel(self.profile, c.channel)
        if c.operation in ("load", "replace") and c.effect_id not in self.effects:
            raise ValueError("That effect has no captured load mapping")
        with self.lock:
            linked = self.links[c.channel // 2]
            channels = [c.channel // 2 * 2, c.channel // 2 * 2 + 1] if linked else [c.channel]
            if linked and c.operation != "load":
                target = c.source if c.operation == "move" else c.slot
                if self.chains[channels[0]][target][0] != self.chains[channels[1]][target][0]:
                    raise RuntimeError("Linked slots contain different effects; unlink to edit them independently")
            after, reserved = {}, []
            for ch in channels:
                inst = None
                if c.operation in ("load", "replace"):
                    inst = self._allocate(c.effect_id, reserved)
                    reserved.append(inst)
                after[ch] = self.afx.change_chain(self.profile, self.chains[ch], c.operation,
                                                  c.slot, source=c.source, instance=inst,
                                                  effect_id=c.effect_id)
            for ch in channels:
                before = self.chains[ch]
                self.chains[ch] = after[ch]
                for t, i in set(before) - set(after[ch]):
                    if t == MEMORY_CAT:
                        self.params.pop(i, None)
                    for hook in self.on_unload:
                        hook(t, i)
                for t, i in set(after[ch]) - set(before):
                    if t == MEMORY_CAT:
                        self.params[i] = dict(MC_DEFAULTS)
        return self.state()

    def change_parameters(self, p: ParameterChange):
        values = self.afx.validate_parameters(self.profile, p.values)
        with self.lock:
            chain = self.chains[p.channel]
            if (MEMORY_CAT, p.instance) not in chain:
                raise RuntimeError(f"That Memory Cat instance is no longer on AFX {p.channel + 1}")
            targets = [p.instance]
            if self.links[p.channel // 2]:
                slot = chain.index((MEMORY_CAT, p.instance))
                t, i = self.chains[p.channel ^ 1][slot]
                if t == MEMORY_CAT:
                    targets.append(i)
            for i in targets:
                self.params[i] = dict(values)
        return {"sent": True, "verified": True, "instance": p.instance, "values": values,
                "mirrored": len(targets) > 1}

    def set_link(self, l: LinkChange):
        if not 0 <= l.pair < 16:
            raise ValueError("AFX link requires a pair in 0..15 and a boolean state")
        with self.lock:
            self.links[l.pair] = l.enabled
        return {"sent": True, "verified": True, "pair": l.pair, "enabled": l.enabled}


class MockParams:
    """afx_params.ParamDriver and afx_bypass.BypassDriver: one parameter block
    and one processing flag per (effect type, copy); blocks are zeros until
    written (the first Tubechild 670 starts with some settings), every effect
    starts active."""

    def __init__(self):
        self.blocks: dict[tuple[int, int], bytes] = {}
        self.active: dict[tuple[int, int], bool] = {}
        self.writes: list[tuple[int, int, bytes]] = []      # for tests
        self.bypass_writes: list[tuple[int, int, bool]] = []

    def read(self, type_id, instance, n):
        key = (type_id, instance)
        if key not in self.blocks:
            self.blocks[key] = bytes([40, 55, 2, 60]) if key == (41, 0) else bytes(n)
        return {"active": self.active.get(key, True), "block": self.blocks[key]}

    def read_active(self, type_id, instance):
        return self.active.get((type_id, instance), True)

    def unloaded(self, type_id, instance):
        """A copy that leaves the rack comes back active (owner-tested on the Orion)."""
        self.active.pop((type_id, instance), None)

    def write_active(self, type_id, instance, active):
        self.active[(type_id, instance)] = bool(active)
        self.bypass_writes.append((type_id, instance, bool(active)))

    def write(self, type_id, instance, block):
        self.blocks[(type_id, instance)] = bytes(block)
        self.writes.append((type_id, instance, bytes(block)))


METER_BASE = 32          # where the per-effect pairs start in the Orion's 0x75 meter report
METER_PAIRS = 16         # the snapshot carries the first 32 bytes = 16 effects


def meters_raw(rack: MockRack, params: "MockParams | None", t: float) -> dict:
    """The snapshot's `meters_raw`, as seen on the real Orion: one [level, gain
    reduction] byte pair per loaded effect in rack order (AFX channel ascending,
    then slot ascending, empty slots not counted); unused pairs read 96, 96.
    level is inverted (lower = louder, 96 = silence); gain reduction is 0 = none,
    larger = more, and only Dynamics effects that aren't bypassed show any.
    Values change twice a second, like Antelope-Ctl's sampling of that report."""
    with rack.lock:
        loaded = [(t_, i) for c in range(N_CHANNELS) for t_, i in rack.chains[c] if t_]
    if rack._dynamics is None:
        rack._dynamics = {e["type_id"] for e in rack.choices if e["category"] == "Dynamics"}
    tick = math.floor(t * 2)
    out = [96] * (2 * METER_PAIRS)
    for n, (type_id, instance) in enumerate(loaded[:METER_PAIRS]):
        phase = tick * 0.9 + type_id * 1.7 + instance * 0.6
        out[2 * n] = round(20 + 10 * math.sin(phase))                       # 10..30
        active = params is None or params.read_active(type_id, instance)
        if type_id in rack._dynamics and active:
            out[2 * n + 1] = round(20 + 20 * math.sin(phase * 1.3 + 1))     # 0..40
        else:
            out[2 * n + 1] = 0
    return {"base": METER_BASE, "bytes": out}


def mount(app: FastAPI):
    rack = MockRack()

    def guarded(fn, *args):
        try:
            return fn(*args)
        except (ValueError, RuntimeError) as e:
            return _bad(str(e))

    @app.get("/api/afx/memorycat-test")
    def afx_state(channel: int = 0, refresh: bool = False):
        return rack.state()

    @app.post("/api/afx/memorycat-test/chain")
    def afx_chain(c: ChainChange):
        return guarded(rack.change_chain, c)

    @app.post("/api/afx/memorycat-test/parameters")
    def afx_parameters(p: ParameterChange):
        return guarded(rack.change_parameters, p)

    @app.post("/api/afx/link")
    def afx_link(l: LinkChange):
        return guarded(rack.set_link, l)

    return rack
