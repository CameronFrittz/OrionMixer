"""UA-Console-style routing on top of the Orion's routing matrix.

The Orion routes by destination channel: every channel of every destination
group (mixer inputs, AFX inputs, physical outputs, ...) takes exactly one
source, written as a whole group (frame.routing_command). The app never
shows that matrix. Instead:

* Strip N has an input picker. Mixes may be routed differently (the
  Launcher allows it), so a change made on one mix tab applies to that mix
  and to every other mix where the strip carries the same source. On a
  console where all four mixes match, that is all four, as in UA Console.
* Inserts run on an AFX channel: one already fed by the strip's source if
  there is one, else a free channel (preferring channel N). Adding the first
  insert wires input -> AFX In K -> AFX Out K -> strip, and removing the last
  one restores the direct route. An AFX channel that other routing uses (for
  example a master chain feeding the monitors) is never re-fed.
* Each output pair (monitors, headphones, line, S/PDIF, ADAT) plays one
  stereo source: a mix, a computer playback pair, S/PDIF in, or nothing.

* Send to computer: DAW input N records strip N. A record channel "follows"
  its strip while it carries the strip's input (dry) or its AFX output (wet,
  "print effects"); following channels are re-pointed whenever the strip's
  input or inserts change. Computer playback is never auto-routed back to
  the computer (that is a loopback, and only happens when picked explicitly).
  Any record channel can instead take a mix output (loopback of a whole mix)
  or any input.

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
REC_DEST = "com_rec"
PHYSICAL_KINDS = ("preamp", "adat", "spdif")   # what "follow" sends to the computer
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
        self.record_channels = min(N_STRIPS, self.channels[self.dest_id[REC_DEST]])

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
            afx_inputs = [self.decode(p) for p in afx_in]
            for c in range(N_STRIPS):
                raw = [self.decode(m[c]) for m in mixes]
                per = []
                for key in raw:
                    # a strip listening to an AFX output is that AFX channel's input plus inserts
                    k = int(key[4:]) if key.startswith("afx:") else None
                    src = afx_inputs[k - 1] if k else key
                    per.append({"input": src, "fx": k is not None, "afx": k, "name": self.short(src)})
                inputs = [m["input"] for m in per]
                strip = {"strip": c + 1, **per[0], "mixes": per, "per_mix": inputs,
                         "varies": len(set(inputs)) > 1}
                # shared reverb (console.py): Mix 2-4 listen to Mix 1's output here
                for side in "LR":
                    if raw == [MUTE] + [f"mix1:{side}"] * 3:
                        strip.update(role="reverb_return", name=f"Reverb {side}")
                        for m in per:
                            m["name"] = f"Reverb {side}"
                strip["rec"] = self._rec_mode(records, strip)
                strips.append(strip)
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
        record = []
        rec = records.get(self.dest_id[REC_DEST])
        if ready and rec is not None:
            for c in range(self.record_channels):
                key = self.decode(rec[c])
                mode = strips[c]["rec"]
                source = {"wet": "strip:wet", "dry": "strip", "follow": "strip"}.get(mode, key)
                record.append({"channel": c + 1, "source": source, "label": self.label(key),
                               "strip": strips[c]["name"], "fx": strips[c]["fx"]})
        return {"available": ready, "strips": strips, "outputs": outputs,
                "strip_sources": self.strip_sources(), "output_sources": self.output_sources(),
                "record": record, "record_sources": self.record_sources(),
                "afx_inputs": [self.decode(p) for p in afx_in] if ready else []}

    # ---- send to computer
    def _dry_target(self, strip: dict) -> str:
        """What a following record channel carries when not printing effects:
        the strip's Mix 1 input, if it is a physical input."""
        kind = strip["input"].partition(":")[0]
        return strip["input"] if kind in PHYSICAL_KINDS else MUTE

    def _rec_mode(self, records: dict, strip: dict):
        """wet | dry | follow (following, nothing to send) | off | other | None."""
        rec = records.get(self.dest_id[REC_DEST])
        c = strip["strip"] - 1
        if rec is None or c >= self.record_channels:
            return None
        cur = self.decode(rec[c])
        if strip["fx"] and cur == f"afx:{strip['afx']}":
            return "wet"
        target = self._dry_target(strip)
        if cur == target:
            return "follow" if target == MUTE else "dry"
        return "off" if cur == MUTE else "other"

    def record_sources(self) -> list[dict]:
        out = [{"key": "strip", "label": "Strip input", "group": "Follow strip"},
               {"key": "strip:wet", "label": "Strip with inserts", "group": "Follow strip"},
               {"key": MUTE, "label": "None", "group": "None"}]
        out += [{"key": f"mix{m}:{side}", "label": f"Mix {m} {side}", "group": "Mixes (loopback)"}
                for m in range(1, 5) for side in "LR"]
        return out + [s for s in self.strip_sources() if s["key"] != MUTE]

    def _rec_change(self, records: dict, c: int, key: str) -> dict:
        dest = self.dest_id[REC_DEST]
        if records.get(dest) is None or c >= self.record_channels:
            return {}
        return {} if self.decode(records[dest][c]) == key else {dest: [(c, key)]}

    def plan_strip_rec(self, records: dict, n: int, mode: str) -> dict:
        c = self._strip(n)
        strip = self.view(records)["strips"][c]
        if strip["rec"] is None:
            raise Refused(f"strip {n} has no computer record channel")
        if mode == "wet":
            if not strip["fx"]:
                raise Refused(f"strip {n} has no inserts to record")
            return self._rec_change(records, c, f"afx:{strip['afx']}")
        if mode == "dry":
            return self._rec_change(records, c, self._dry_target(strip))
        if mode == "off":
            return self._rec_change(records, c, MUTE)
        raise Refused("record mode must be dry, wet or off")

    def plan_record(self, records: dict, channel: int, source: str) -> dict:
        if not 1 <= channel <= self.record_channels:
            raise Refused(f"computer record channel {channel} out of range 1..{self.record_channels}")
        if source == "strip":
            return self.plan_strip_rec(records, channel, "dry")
        if source == "strip:wet":
            return self.plan_strip_rec(records, channel, "wet")
        kind = source.partition(":")[0]
        if source != MUTE and kind not in STRIP_KINDS and kind not in self.stereo:
            raise Refused(f"{source!r} can't be sent to the computer from here")
        self.encode(source)
        return self._rec_change(records, channel - 1, source)

    def plan_record_follow_all(self, records: dict) -> dict:
        """Point every record channel at its strip, keeping printed (wet) ones."""
        strips = self.view(records)["strips"]
        dest = self.dest_id[REC_DEST]
        if records.get(dest) is None or not strips:
            raise Refused("routing hasn't been read from the Orion yet")
        changes = [(s["strip"] - 1, self._dry_target(s)) for s in strips[:self.record_channels]
                   if s["rec"] not in ("wet", "dry", "follow")]
        return {dest: changes} if changes else {}

    # ---- planning writes: returns {dest id: [(channel, key), ...]} in write order
    def _strip(self, n: int) -> int:
        if not 1 <= n <= N_STRIPS:
            raise Refused(f"strip {n} out of range 1..{N_STRIPS}")
        return n - 1

    def _mix_state(self, records: dict, n: int, mix: int, only: bool = False):
        """(strip view, this mix's state, mixes that carry the same thing).

        Mixes can be routed differently (Antelope's Launcher allows it), so a
        change made on one mix tab applies to that mix and to every other mix
        where the strip currently carries the same source the same way."""
        c = self._strip(n)
        if not 0 <= mix < len(MIX_DESTS):
            raise Refused(f"mix {mix + 1} out of range")
        view = self.view(records)
        if not view["available"]:
            raise Refused("routing hasn't been read from the Orion yet")
        strip = view["strips"][c]
        cur = strip["mixes"][mix]
        group = [mix] if only else [
            i for i, m in enumerate(strip["mixes"])
            if (m["input"], m["afx"]) == (cur["input"], cur["afx"])]
        return strip, cur, group

    def _afx_users(self, records: dict, k: int, ignore=()) -> int:
        """How many destination channels listen to AFX output k, apart from `ignore`."""
        pair = self.encode(f"afx:{k}")
        return sum(1 for dest, pairs in records.items() for ch, p in enumerate(pairs or [])
                   if tuple(p) == pair and (dest, ch) not in ignore)

    def _pick_afx(self, records: dict, n: int, source: str) -> int:
        """An AFX channel for strip n's inserts: one already fed by the same
        source, else a free one (nothing routed in or out), preferring n."""
        afx_in = [self.decode(p) for p in records[self.dest_id["afx_in"]]]
        order = [n, *[k for k in range(1, len(afx_in) + 1) if k != n]]
        if source != MUTE:
            for k in order:
                if afx_in[k - 1] == source:
                    return k
        for k in order:
            if afx_in[k - 1] == MUTE and self._afx_users(records, k) == 0:
                return k
        raise Refused("every effect channel is already in use by other routing")

    def plan_strip_input(self, records: dict, n: int, source: str, mix: int = 0,
                         only: bool = False) -> dict:
        c = self._strip(n)
        if source != MUTE and source.partition(":")[0] not in STRIP_KINDS:
            raise Refused(f"{source!r} can't feed a mixer strip")
        self.encode(source)
        strip, cur, group = self._mix_state(records, n, mix, only)
        if strip.get("role"):
            raise Refused(f"strip {n} is the shared reverb return; turn shared reverb off to use it")
        if cur["fx"]:
            mine = {(self.dest_id[MIX_DESTS[i]], c) for i in group} | {(self.dest_id[REC_DEST], c)}
            if self._afx_users(records, cur["afx"], ignore=mine):
                raise Refused(f"AFX {cur['afx']} also feeds other outputs, so its input can't be "
                              f"changed from this strip. Remove the strip's inserts first.")
            plan = {self.dest_id["afx_in"]: [(cur["afx"] - 1, source)]}
        else:
            plan = {self.dest_id[MIX_DESTS[i]]: [(c, source)] for i in group}
        if 0 in group and strip["rec"] in ("dry", "follow"):   # the record channel keeps following
            plan.update(self._rec_change(records, c, self._dry_target({**strip, "input": source})))
        return plan

    def plan_strip_fx(self, records: dict, n: int, enabled: bool, mix: int = 0,
                      only: bool = False) -> dict:
        c = self._strip(n)
        strip, cur, group = self._mix_state(records, n, mix, only)
        if cur["fx"] == enabled:
            return {}
        dests = [self.dest_id[MIX_DESTS[i]] for i in group]
        if enabled:
            if strip.get("role"):
                raise Refused(f"strip {n} is the shared reverb return and can't take inserts")
            k = self._pick_afx(records, n, cur["input"])
            plan = {}
            if self.decode(records[self.dest_id["afx_in"]][k - 1]) != cur["input"]:
                plan[self.dest_id["afx_in"]] = [(k - 1, cur["input"])]   # feed the effect first
            plan.update({d: [(c, f"afx:{k}")] for d in dests})
            return plan
        k = cur["afx"]
        plan = {d: [(c, cur["input"])] for d in dests}
        mine = {(d, c) for d in dests} | {(self.dest_id[REC_DEST], c)}
        if self._afx_users(records, k, ignore=mine) == 0:
            plan[self.dest_id["afx_in"]] = [(k - 1, MUTE)]   # nothing else uses it: free the channel
        if 0 in group and strip["rec"] == "wet":   # nothing left to print: record the input again
            plan.update(self._rec_change(records, c, self._dry_target(strip)))
        return plan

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
    mix: int = 0
    only: bool = False   # change this mix alone, even if other mixes carry the same source


class StripFx(BaseModel):
    strip: int
    enabled: bool
    mix: int = 0
    only: bool = False


class OutputSource(BaseModel):
    output: str
    pair: int = 0
    source: str


class StripRec(BaseModel):
    strip: int
    mode: str   # dry | wet | off


class RecordSource(BaseModel):
    channel: int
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
        return run(lambda rec: router.plan_strip_input(rec, r.strip, r.source, r.mix, r.only))

    @app.post("/api/orion/routing/strip-fx")
    def strip_fx(r: StripFx):
        return run(lambda rec: router.plan_strip_fx(rec, r.strip, r.enabled, r.mix, r.only))

    @app.post("/api/orion/routing/output")
    def output(r: OutputSource):
        return run(lambda rec: router.plan_output(r.output, r.pair, r.source))

    @app.post("/api/orion/routing/strip-rec")
    def strip_rec(r: StripRec):
        return run(lambda rec: router.plan_strip_rec(rec, r.strip, r.mode))

    @app.post("/api/orion/routing/record")
    def record(r: RecordSource):
        return run(lambda rec: router.plan_record(rec, r.channel, r.source))

    @app.post("/api/orion/routing/record-follow")
    def record_follow():
        return run(router.plan_record_follow_all)
