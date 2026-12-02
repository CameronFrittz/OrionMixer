"""Mock mode: a simulated Orion Studio SC speaking the same HTTP API as the real
device server (Antelope-Ctl webui/server.py). Used for UI work without
hardware, CI, and screenshots. Only the endpoints the app uses are mocked;
value ranges and encodings follow the Orion profile:

  mixer fader  raw dB attenuation 0..90   (0 = unity)
  mixer pan    -30..+30
  reverb send  0..96 inverted              (0 = unity, 96 = -inf), Mix 1 only
  bus level    0..96 inverted              (0 = 0 dB, 96 = silent)
  meters       raw 0..96 inverted          (96 = silence)

Inputs (preamps, ADAT, S/PDIF) go through the same inputs.py rules as the
real backend, with limits read from the vendored Orion profile.
"""
import asyncio
import json
import math
import random
import threading
import time

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import ALLOWED_ORIGINS, __version__, afx_art, afx_bypass, afx_ext, afx_params, console, inputs, mock_afx, mock_routing, sessions, vendor_root

N_MIXES = 4
N_STRIPS = 32
REVERB_PARAMS = ["room_size", "color", "pre_delay", "early_ref_gain",
                 "late_ref_delay", "richness", "reverb_time", "reverb_level"]
BUSES = [(0, "monitor_a", "Monitor A"), (1, "headphone_1", "Headphone 1"),
         (2, "headphone_2", "Headphone 2"), (3, "line_out", "Line Out"),
         (4, "reamp", "Reamp"), (5, "monitor_b", "Monitor B")]


class MockDevice:
    def __init__(self, seed: int = 7):
        rnd = random.Random(seed)
        self.lock = threading.Lock()
        self.version = 0
        self.selected_mix = 0
        self.mixer = {
            m: [{"ch": i, "fader": 0 if i == 0 else rnd.choice([0, 3, 6, 10, 90]),
                 "pan": 0 if i == 0 else rnd.choice([-30, -12, 0, 0, 12, 30]),
                 "send": 96 if m != 0 or i == 0 else rnd.choice([20, 40, 96]),
                 "mute": False, "solo": False}
                for i in range(N_STRIPS + 1)]
            for m in range(N_MIXES)
        }
        self.solo_state = {}
        self.reverb = [{"params": {p: 50 for p in REVERB_PARAMS},
                        "enabled": m == 0, "wet": None} for m in range(N_MIXES)]
        self.buses = [{"bus": b, "name": n, "label": l, "level": 20,
                       "dim": False, "mute": False, "mute_ambiguous": False,
                       "mono": False} for b, n, l in BUSES]
        # a few strips carry "signal" so meters move
        self.active = {1: 0.8, 2: 0.7, 5: 0.5, 6: 0.5, 9: 0.35, 17: 0.6, 18: 0.6}
        presets = [("mic", 42, True), ("mic", 38, False), ("hiz", 18, False),
                   ("line", 0, False)]
        self.channels = [
            {"ch": c, "mode": presets[c][0] if c < 4 else "mic",
             "gain": presets[c][1] if c < 4 else 30,
             "phantom": presets[c][2] if c < 4 else False, "phase_invert": False}
            for c in range(N_PREAMPS)]
        self.adat = [{"ch": c, "gain": 0} for c in range(16)]
        self.spdif = [{"ch": c, "gain": 0} for c in range(2)]
        self.links = {"preamp": [False] * 6, "adat": [False] * 8, "spdif": [False]}
        self.link_rb_ver = 1
        self.input_active = {0: 0.75, 1: 0.55, 2: 0.6}
        self.afx_meters = None      # set once the rack exists: t -> the snapshot's meters_raw

    def _meter_raw(self, ch: int, t: float) -> int:
        amp = self.active.get(ch)
        if not amp:
            return 96
        level = amp * (0.55 + 0.45 * abs(math.sin(t * (1.3 + ch * 0.17))))
        level *= random.uniform(0.85, 1.0)
        return max(0, min(96, round(96 - level * 96)))

    def snapshot(self) -> dict:
        t = time.time()
        fx = self.afx_meters(t) if self.afx_meters else None
        with self.lock:
            strips = [{"ch": ch, "raw": (r := self._meter_raw(ch, t)), "silence": r >= 96}
                      for ch in range(1, N_STRIPS + 1)]
            in_meters = []
            for c in range(N_PREAMPS):
                amp = self.input_active.get(c, 0)
                raw = 96 if not amp else max(0, min(96, round(96 - amp * 96 * (
                    0.6 + 0.4 * abs(math.sin(t * (1.1 + c * 0.3)))))))
                in_meters.append({"raw": raw, "db": None, "clip": raw <= 1,
                                  "silence": raw >= 96})
            return {
                "online": True,
                "channels": [dict(c) for c in self.channels],
                "adat": [dict(c) for c in self.adat],
                "spdif": [dict(c) for c in self.spdif],
                "input_meters": in_meters,
                "link_rb_ver": self.link_rb_ver,
                "ts": t,
                "mock": True,
                "buses": [dict(b) for b in self.buses],
                "mixer_meters": {"mix": self.selected_mix, "strips": strips,
                                 "raw_range": [0, 96], "silence_raw": 96,
                                 "noise_floor_raw": None},
                "sample_rate_idx": 2,
                "rb_ver": 1,
                # one [level, gain reduction] pair per loaded effect, like the real Orion
                **({"meters_raw": fx} if fx else {}),
            }


N_PREAMPS = 12


class MockInputs:
    """inputs.InputDriver that applies ops to the simulated device."""

    def __init__(self, dev: "MockDevice", rules: inputs.InputRules):
        self.dev, self.rules = dev, rules
        self.mode_names = {v: k for k, v in rules.mode_values.items()}

    def channels(self):
        with self.dev.lock:
            return [dict(c) for c in self.dev.channels]

    def digital(self):
        with self.dev.lock:
            return {"adat": [dict(c) for c in self.dev.adat],
                    "spdif": [dict(c) for c in self.dev.spdif]}

    def links(self):
        with self.dev.lock:
            return {k: list(v) for k, v in self.dev.links.items()}

    def execute(self, ops):
        d = self.dev
        with d.lock:
            for op in ops:
                if op[0] == "link":
                    _, bank, pair, enabled = op
                    d.links[bank][pair] = enabled
                    d.link_rb_ver += 1
                    continue
                _, name, ch, value = op
                if name == "input_mode":
                    d.channels[ch]["mode"] = self.mode_names[value]
                elif name in ("gain", "phantom", "phase_invert"):
                    d.channels[ch][name] = value if name == "gain" else bool(value)
                elif name in ("adat_gain", "spdif_gain"):
                    getattr(d, name.split("_")[0])[ch]["gain"] = value
                else:
                    raise HTTPException(500, f"mock can't apply {name}")


DEV = MockDevice()
app = FastAPI(title="OrionMixer mock backend")
# same DNS-rebinding guard as the real server
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS,
                   allow_methods=["GET", "POST"], allow_headers=["*"])


class MixStrip(BaseModel):
    mix: int
    channel: int
    fader: int | None = None
    pan: int | None = None
    send: int | None = None
    mute: bool | None = None
    solo: bool | None = None


class MixSolo(BaseModel):
    mix: int
    channel: int
    on: bool


class MixerSelect(BaseModel):
    mix: int


class AuraVerbChange(BaseModel):
    mix: int = 0
    param: str | None = None
    value: int | None = None
    enabled: bool | None = None


class Bus(BaseModel):
    bus: int
    level: int


class BusToggle(BaseModel):
    bus: int
    param: str
    on: bool


def _bad(msg: str):
    raise HTTPException(status_code=400, detail=msg)


@app.get("/api/orion/health")
def health():
    return {"backend": "mock", "version": __version__,
            "device": "Antelope Orion Studio Synergy Core (simulated)",
            "online": True, "reason": None, "detail": None}


@app.get("/api/state")
def state():
    return {"version": DEV.version, **DEV.snapshot()}


@app.get("/api/stream")
async def stream():
    async def gen():
        while True:
            DEV.version += 1
            yield f"data: {json.dumps({'version': DEV.version, **DEV.snapshot()})}\n\n"
            await asyncio.sleep(0.04)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


@app.get("/api/mixer")
def mixer():
    with DEV.lock:
        current = {str(m): [dict(s) for s in slots] for m, slots in DEV.mixer.items()}
    return {"available": True, "n_mixes": N_MIXES, "channels_per_mix": N_STRIPS,
            "has_master": True, "has_send": True, "send_mixes": [0],
            "send_master": False,
            "ranges": {"fader": [0, 90], "pan": [-30, 30], "send": [0, 96]},
            "current": current}


@app.post("/api/mix")
def mix(s: MixStrip):
    if not 0 <= s.mix < N_MIXES:
        _bad(f"mix {s.mix} out of range")
    if not 0 <= s.channel <= N_STRIPS:
        _bad(f"channel {s.channel} out of range")
    if s.send is not None and (s.mix != 0 or s.channel == 0):
        _bad("this mixer strip has no Gazelle Reverb send")
    with DEV.lock:
        cur = DEV.mixer[s.mix][s.channel]
        if s.fader is not None:
            cur["fader"] = max(0, min(90, abs(s.fader)))
        if s.pan is not None:
            cur["pan"] = max(-30, min(30, s.pan))
        if s.send is not None:
            cur["send"] = max(0, min(96, s.send))
        if s.mute is not None:
            cur["mute"] = bool(s.mute)
        if s.solo is not None:
            cur["solo"] = bool(s.solo)
    return {"ok": True}


@app.post("/api/mix-solo")
def mix_solo(s: MixSolo):
    """Host-side solo like the real server: soloed strips play, the rest are
    muted, and the pre-solo mutes come back when the last solo is released."""
    if not 0 <= s.mix < N_MIXES or not 1 <= s.channel <= N_STRIPS:
        _bad("no such strip")
    with DEV.lock:
        slots = DEV.mixer[s.mix]
        group = DEV.solo_state.get(s.mix)
        if s.on:
            if group is None:
                group = DEV.solo_state[s.mix] = {
                    "restore": [(x["mute"], x["solo"]) for x in slots], "active": set()}
            group["active"].add(s.channel)
        elif group is not None:
            group["active"].discard(s.channel)
        active = group["active"] if group else set()
        for i, x in enumerate(slots[1:], start=1):
            if active:
                x["mute"], x["solo"] = i not in active, i in active
            elif group is not None:
                x["mute"], x["solo"] = group["restore"][i]
            else:
                x["mute"], x["solo"] = False, False
        if not active:
            DEV.solo_state.pop(s.mix, None)
    return {"ok": True}


@app.post("/api/mixer-select")
def mixer_select(s: MixerSelect):
    if not 0 <= s.mix < N_MIXES:
        _bad(f"mix {s.mix} out of range")
    with DEV.lock:
        DEV.selected_mix = s.mix
    return {"ok": True, "mix": s.mix}


@app.get("/api/auraverb")
def auraverb():
    with DEV.lock:
        current = [{"params": dict(r["params"]), "enabled": r["enabled"],
                    "wet": r["wet"]} for r in DEV.reverb]
    return {"available": True, "mix": 0, "params": REVERB_PARAMS,
            "range": [0, 100], "current": current}


@app.post("/api/auraverb")
def auraverb_change(c: AuraVerbChange):
    if c.mix != 0:
        _bad("only the profile-confirmed Gazelle Reverb mix is available")
    if c.param is not None and c.param not in REVERB_PARAMS:
        _bad(f"unknown Gazelle Reverb parameter {c.param!r}")
    if c.value is not None and not 0 <= c.value <= 100:
        _bad("value outside 0..100")
    with DEV.lock:
        rec = DEV.reverb[c.mix]
        if c.param is not None and c.value is not None:
            rec["params"][c.param] = c.value
        if c.enabled is not None:
            rec["enabled"] = c.enabled
    return {"ok": True}


@app.post("/api/bus")
def bus(b: Bus):
    with DEV.lock:
        for item in DEV.buses:
            if item["bus"] == b.bus:
                item["level"] = max(0, min(96, b.level))
                return {"ok": True}
    _bad(f"unknown bus {b.bus}")


@app.post("/api/bus-toggle")
def bus_toggle(t: BusToggle):
    if t.param not in ("dim", "mute", "mono"):
        _bad("bad param -- dim|mute|mono")
    with DEV.lock:
        for item in DEV.buses:
            if item["bus"] == t.bus:
                item[t.param] = t.on
                return {"ok": True}
    _bad(f"unknown bus {t.bus}")


class MockMixer:
    """console.MixerDriver over the simulated mixer."""

    def current(self):
        with DEV.lock:
            return {m: [dict(s) for s in slots] for m, slots in DEV.mixer.items()}

    def write(self, m, ch, **fields):
        mix(MixStrip(mix=m, channel=ch, **fields))

    def solo(self, m, ch, on):
        mix_solo(MixSolo(mix=m, channel=ch, on=on))


afx_ext.mount(app)
_rack = mock_afx.mount(app)
_params = mock_afx.MockParams()
_rack.on_unload.append(_params.unloaded)
DEV.afx_meters = lambda t: mock_afx.meters_raw(_rack, _params, t)
_param_service = afx_params.mount(app, _rack.state, _params)   # experimental effect settings
afx_bypass.mount(app, _rack.state, _params, _param_service.lock)   # experimental effect bypass
from . import meter_probe  # noqa: E402
meter_probe.mount(app, available=False)       # the meter finder needs the real Orion
afx_art.mount(app)                            # effect faceplates (layouts + Antelope's own pictures, if installed)
_router, _routes = mock_routing.mount(app)
class MockReverb:
    def current(self):
        with DEV.lock:
            return {"params": dict(DEV.reverb[0]["params"]), "enabled": DEV.reverb[0]["enabled"]}

    def set(self, **change):
        auraverb_change(AuraVerbChange(mix=0, **{k: v for k, v in change.items() if v is not None}))


_desk = console.Console(MockMixer(), _router, _routes)
console.mount(app, _desk)
_rules = inputs.load_rules(vendor_root() / "profiles" / "orion_studio_sc.json")
_inputs = MockInputs(DEV, _rules)
inputs.mount(app, _rules, _inputs)
sessions.mount(app, sessions.Sessions(_desk, _rules, _inputs, MockReverb()))


def run(port: int):
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
