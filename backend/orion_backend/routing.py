"""UA-Console-style routing on top of the Orion's routing matrix.

The Orion routes by destination channel: every channel of every destination
group (mixer inputs, AFX inputs, physical outputs, ...) takes exactly one
source, written as a whole group (frame.routing_command). The app never
shows that matrix. Instead:

* Strip N's input is one source shared by all four mixes. Mix 1 is the
  monitor mix and Mixes 2-4 are cue mixes, as in UA Console: the picker
  writes mix_ch1..4 channel N together.
* Inserts on strip N run on AFX channel N. Adding the first insert wires
  input -> AFX In N -> AFX Out N -> strip N in every mix, and removing the
  last one restores the direct route. HARDWARE CHECK NEEDED: the
  AFX In N -> rack N -> AFX Out N correspondence is Antelope-Ctl's intended
  path, not yet a capture-confirmed contract.
* Each output pair (monitors, headphones, line, S/PDIF, ADAT) plays one
  stereo source: a mix, a computer playback pair, S/PDIF in, or nothing.

Sources are keys like "preamp:3", "compplay:12", "mix2:L", "mute".
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

N_STRIPS = 32
MIX_DESTS = ("mix_ch1", "mix_ch2", "mix_ch3", "mix_ch4")
# outputs in the order the Outputs panel shows them, (name, label, pair labels)
OUTPUTS = ("monitor_a", "monitor_b", "headphone_1", "headphone_2",
           "line_out", "spdif_out", "adat_out")
# what a strip may listen to: physical inputs and the computer. Mix outputs
# are left out (feedback into the mixer is untested) and so are the
# oscillators (full-scale test tones) and AFX outs (inserts handle those).
STRIP_KINDS = ("preamp", "adat", "spdif", "compplay")
MUTE = "mute"


class Refused(ValueError):
    """Not a route the app allows; nothing was sent."""


class Router:
    """Pure routing logic for one profile, using the vendor's source codec."""

    def __init__(self, profile: dict):
        from antelope import protocol as proto

        self.proto, self.profile = proto, profile
        rc = profile["frame"]["routing_command"]
        self.dest_id = {name: int(i) for i, name in rc["addressable_destinations"].items()}
        self.dest_name = {v: k for k, v in self.dest_id.items()}
        self.channels = {int(i): int(n) for i, n in rc["destination_channels"].items()}
        self.labels = {int(i): s for i, s in rc.get("destination_labels", {}).items()}
        numbered, stereo, _mute = proto._route_catalog(profile)
        self.numbered = {k: v[2] for k, v in numbered.items()}   # kind -> count
        self.stereo = tuple(stereo)

    # ---- source keys <-> (bank, idx)
    def encode(self, key: str) -> tuple[int, int]:
        if key == MUTE:
            kind, num = "mute", None
        else:
            kind, _, num = key.partition(":")
            if not num:
                raise Refused(f"bad source {key!r}")
        try:
            return tuple(self.proto.resolve_route_source(self.profile, kind, num))
        except ValueError as e:
            raise Refused(str(e)) from None

    def decode(self, pair) -> str:
        key = self.proto.route_source_key(self.profile, int(pair[0]), int(pair[1]))
        if key is None:
            return f"raw:{pair[0]}:{pair[1]}"
        return MUTE if key.startswith("mute") else key

    def label(self, key: str) -> str:
        if key == MUTE:
            return "None"
        kind, _, n = key.partition(":")
        return {"preamp": f"Preamp {n}", "adat": f"ADAT {n}", "spdif": f"S/PDIF {n}",
                "compplay": f"Computer {n}", "afx": f"AFX {n}", "osc": f"Oscillator {n}",
                }.get(kind, f"{kind.replace('mix', 'Mix ')} {n}" if kind.startswith("mix") else key)

    def short(self, key: str) -> str:
        if key == MUTE:
            return "—"
        kind, _, n = key.partition(":")
        return {"preamp": f"Pre {n}", "adat": f"ADAT {n}", "spdif": f"SPDIF {n}",
                "compplay": f"DAW {n}"}.get(kind, self.label(key))

    def strip_sources(self) -> list[dict]:
        out = [{"key": MUTE, "label": "None", "group": "None"}]
        groups = {"preamp": "Preamps", "adat": "ADAT", "spdif": "S/PDIF", "compplay": "Computer"}
        for kind in STRIP_KINDS:
            nums = ["L", "R"] if kind in self.stereo else range(1, self.numbered[kind] + 1)
            out += [{"key": f"{kind}:{n}", "label": self.label(f"{kind}:{n}"), "group": groups[kind]}
                    for n in nums]
        return out

    def output_sources(self) -> list[dict]:
        out = [{"key": f"mix{m}", "label": f"Mix {m}", "group": "Mixes"} for m in range(1, 5)]
        out += [{"key": f"compplay:{n}-{n + 1}", "label": f"Computer {n}-{n + 1}", "group": "Computer"}
                for n in range(1, self.numbered["compplay"], 2)]
        out += [{"key": "spdif", "label": "S/PDIF in", "group": "Inputs"},
                {"key": MUTE, "label": "Off", "group": "None"}]
        return out

    def stereo_pair(self, source: str) -> tuple[str, str]:
        """An output source -> its (left, right) channel source keys."""
        if source == MUTE:
            return MUTE, MUTE
        if source in self.stereo:
            return f"{source}:L", f"{source}:R"
        kind, _, rng = source.partition(":")
        if kind == "compplay" and "-" in rng:
            a, b = (int(x) for x in rng.split("-"))
            if b == a + 1 and a % 2 == 1:
                return f"compplay:{a}", f"compplay:{b}"
        raise Refused(f"{source!r} is not an output source")

    # ---- reading the current state (records: dest id -> [(bank, idx), ...])
    def view(self, records: dict) -> dict:
        mixes = [records.get(self.dest_id[d]) for d in MIX_DESTS]
        afx_in = records.get(self.dest_id["afx_in"])
        ready = all(m is not None for m in mixes) and afx_in is not None
        strips = []
        if ready:
            for c in range(N_STRIPS):
                keys = [self.decode(m[c]) for m in mixes]
                fx = all(k == f"afx:{c + 1}" for k in keys)
                if fx:
                    keys = [self.decode(afx_in[c])] * 4
                strips.append({"strip": c + 1, "input": keys[0], "per_mix": keys,
                               "varies": len(set(keys)) > 1, "fx": fx,
                               "name": self.short(keys[0])})
        outputs = []
        for name in OUTPUTS:
            dest = self.dest_id[name]
            rec = records.get(dest)
            n = self.channels[dest]
            pairs = []
            for p in range(n // 2):
                cur = None
                if rec is not None:
                    left, right = self.decode(rec[2 * p]), self.decode(rec[2 * p + 1])
                    cur = next((s["key"] for s in self.output_sources()
                                if self.stereo_pair(s["key"]) == (left, right)), "custom")
                label = self.labels.get(dest, name) if n == 2 else \
                    f"{self.labels.get(dest, name)} {2 * p + 1}-{2 * p + 2}"
                pairs.append({"pair": p, "label": label, "source": cur})
            outputs.append({"name": name, "dest": dest, "pairs": pairs})
        return {"available": ready, "strips": strips, "outputs": outputs,
                "strip_sources": self.strip_sources(), "output_sources": self.output_sources()}

    # ---- planning writes: returns {dest id: [(channel, key), ...]} in write order
    def _strip(self, n: int) -> int:
        if not 1 <= n <= N_STRIPS:
            raise Refused(f"strip {n} out of range 1..{N_STRIPS}")
        return n - 1

    def plan_strip_input(self, records: dict, n: int, source: str) -> dict:
        c = self._strip(n)
        if source != MUTE and source.partition(":")[0] not in STRIP_KINDS:
            raise Refused(f"{source!r} can't feed a mixer strip")
        self.encode(source)
        if self.view(records)["strips"][c]["fx"]:
            return {self.dest_id["afx_in"]: [(c, source)]}
        return {self.dest_id[d]: [(c, source)] for d in MIX_DESTS}

    def plan_strip_fx(self, records: dict, n: int, enabled: bool) -> dict:
        c = self._strip(n)
        strip = self.view(records)["strips"][c]
        if strip["fx"] == enabled:
            return {}
        if enabled:
            if strip["varies"]:
                raise Refused(f"strip {n} has different inputs per mix; pick one input first")
            plan = {self.dest_id["afx_in"]: [(c, strip["input"])]}
            plan.update({self.dest_id[d]: [(c, f"afx:{n}")] for d in MIX_DESTS})
            return plan
        return {self.dest_id[d]: [(c, strip["input"])] for d in MIX_DESTS}

    def plan_output(self, name: str, pair: int, source: str) -> dict:
        if name not in OUTPUTS:
            raise Refused(f"unknown output {name!r}")
        dest = self.dest_id[name]
        if not 0 <= pair < self.channels[dest] // 2:
            raise Refused(f"{name} has no pair {pair}")
        left, right = self.stereo_pair(source)
        return {dest: [(2 * pair, left), (2 * pair + 1, right)]}

    def apply(self, records: dict, plan: dict) -> dict:
        """Full new records for every planned dest (records must hold them)."""
        out = {}
        for dest, changes in plan.items():
            if records.get(dest) is None:
                raise Refused("routing hasn't been read from the Orion yet")
            pairs = list(records[dest])
            for ch, key in changes:
                if not 0 <= ch < self.channels[dest] == len(pairs):
                    raise Refused(f"destination {dest} has no channel {ch}")
                pairs[ch] = self.encode(key)
            out[dest] = pairs
        return out


# ---- HTTP -------------------------------------------------------------------

class StripInput(BaseModel):
    strip: int
    source: str


class StripFx(BaseModel):
    strip: int
    enabled: bool


class OutputSource(BaseModel):
    output: str
    pair: int = 0
    source: str


class RoutingDriver:
    """records(): cached {dest: pairs}; write(plan): read fresh, apply with
    router.apply, write each group, read back and verify. Raises on failure."""

    def records(self) -> dict: ...
    def write(self, router: Router, plan: dict) -> None: ...


def mount(app: FastAPI, router: Router, driver: RoutingDriver):
    def run(build):
        try:
            plan = build(driver.records())
            if plan:
                driver.write(router, plan)
        except Refused as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None
        return router.view(driver.records())

    @app.get("/api/orion/routing")
    def routing():
        return router.view(driver.records())

    @app.post("/api/orion/routing/strip-input")
    def strip_input(r: StripInput):
        return run(lambda rec: router.plan_strip_input(rec, r.strip, r.source))

    @app.post("/api/orion/routing/strip-fx")
    def strip_fx(r: StripFx):
        return run(lambda rec: router.plan_strip_fx(rec, r.strip, r.enabled))

    @app.post("/api/orion/routing/output")
    def output(r: OutputSource):
        return run(lambda rec: router.plan_output(r.output, r.pair, r.source))
