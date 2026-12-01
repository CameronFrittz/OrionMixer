"""Console features the Orion's own software doesn't have, built only from
confirmed device writes (mixer strips, solo, routing). Shared by the real and
mock backends.

* Copy one mix's balance to another, clear solos / mutes.
* Shared reverb: the Orion's Gazelle Reverb only exists on Mix 1 (sends on
  Mix 1 strips; writes to the Mix 2-4 reverb blocks are untested upstream, and
  Mix 2-4 strips have no send). To get reverb in every mix, Mix 1 becomes a
  reverb bus, like an aux in UA Console:
    - Mix 1 strip faders go to -inf, so Mix 1's output is the reverb only
    - strips 31/32 of Mix 2-4 listen to Mix 1 L/R: the reverb return, with
      its own level in each mix
    - Mix 1's balance moves to Mix 2, and outputs that played Mix 1 play
      Mix 2, so what you hear doesn't change
  HARDWARE CHECK NEEDED: this only works if the reverb send is PRE-fader
  (not documented upstream). Everything changed is saved first and restored
  exactly when shared reverb is turned off.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import routing as rt

N_MIXES = 4
RETURN_STRIPS = (31, 32)        # 1-based strips that carry the reverb return
BUS_MIX, MAIN_MIX = 0, 1        # 0-based: Mix 1 is the bus, Mix 2 becomes the main mix
RETURN_FADER = 12               # -12 dB to start with
FADER_OFF = 90
BALANCE = ("fader", "pan", "mute")


class Refused(ValueError):
    pass


def state_dir() -> Path:
    d = Path(os.environ.get("ORION_STATE_DIR") or Path.home() / ".orion-mixer")
    d.mkdir(parents=True, exist_ok=True)
    return d


class MixerDriver:
    """current() -> {mix: [slot, ...]} (slot 0 = mix output); write/solo queue
    confirmed mix_command writes in order."""

    def current(self) -> dict: ...
    def write(self, mix: int, ch: int, **fields) -> None: ...
    def solo(self, mix: int, ch: int, on: bool) -> None: ...


class Console:
    def __init__(self, mixer: MixerDriver, router: rt.Router, routes: rt.RoutingDriver):
        self.mixer, self.router, self.routes = mixer, router, routes
        self.snapshot_path = state_dir() / "shared-reverb.json"

    # ---- mixes
    def _mix(self, m: int) -> list[dict]:
        if not 0 <= m < N_MIXES:
            raise Refused(f"mix {m + 1} out of range")
        slots = self.mixer.current().get(m)
        if not slots or len(slots) < 33:
            raise Refused("the mixer hasn't been read from the Orion yet")
        return slots

    def _apply(self, m: int, ch: int, cur: dict, want: dict):
        diff = {k: v for k, v in want.items() if cur.get(k) != v}
        if diff:
            self.mixer.write(m, ch, **diff)
        return bool(diff)

    def copy_mix(self, source: int, target: int, strips=range(0, 33)) -> int:
        if source == target:
            raise Refused("pick two different mixes")
        src, dst = self._mix(source), self._mix(target)
        if any(s["solo"] for s in src[1:]) or any(s["solo"] for s in dst[1:]):
            raise Refused("clear the solos in both mixes first")
        return sum(self._apply(target, ch, dst[ch], {k: src[ch][k] for k in BALANCE})
                   for ch in strips)

    def clear(self, m: int, what: str) -> int:
        slots = self._mix(m)
        if what == "solo":
            soloed = [s["ch"] for s in slots[1:] if s["solo"]]
            for ch in soloed:
                self.mixer.solo(m, ch, False)
            return len(soloed)
        if what == "mute":
            if any(s["solo"] for s in slots[1:]):
                raise Refused("clear the solos first; solo is what's muting the other strips")
            return sum(self._apply(m, s["ch"], s, {"mute": False}) for s in slots[1:])
        raise Refused("clear what? solo or mute")

    # ---- shared reverb
    def reverb_status(self) -> dict:
        rec = self.routes.records()
        r = self.router
        try:
            mixes = [rec[r.dest_id[d]] for d in rt.MIX_DESTS]
        except KeyError:
            return {"available": False, "enabled": False}
        idx = [n - 1 for n in RETURN_STRIPS]
        want = [r.encode("mix1:L"), r.encode("mix1:R")]
        mute = r.encode(rt.MUTE)
        enabled = (all(tuple(mixes[0][i]) == mute for i in idx)
                   and all([tuple(m[i]) for i in idx] == want for m in mixes[1:]))
        free = all(tuple(m[i]) == mute for m in mixes for i in idx)
        return {"available": True, "enabled": enabled, "return_strips": list(RETURN_STRIPS),
                "bus_mix": BUS_MIX, "main_mix": MAIN_MIX,
                "can_enable": enabled or free,
                "reason": None if enabled or free else
                f"Strips {RETURN_STRIPS[0]} and {RETURN_STRIPS[1]} carry the reverb return. "
                "Set their inputs to None first.",
                "has_snapshot": self.snapshot_path.exists()}

    def _return_plan(self, enabled: bool) -> dict:
        r = self.router
        plan = {}
        for d in rt.MIX_DESTS[1:]:
            plan[r.dest_id[d]] = [(RETURN_STRIPS[0] - 1, "mix1:L" if enabled else rt.MUTE),
                                  (RETURN_STRIPS[1] - 1, "mix1:R" if enabled else rt.MUTE)]
        return plan

    def _outputs_playing(self, source: str) -> list[tuple[str, int]]:
        view = self.router.view(self.routes.records())
        return [(o["name"], p["pair"]) for o in view["outputs"] for p in o["pairs"]
                if p["source"] == source]

    def enable_shared_reverb(self) -> dict:
        st = self.reverb_status()
        if not st["available"]:
            raise Refused("routing hasn't been read from the Orion yet")
        if st["enabled"]:
            return st
        if not st["can_enable"]:
            raise Refused(st["reason"])
        mixes = {m: self._mix(m) for m in range(N_MIXES)}
        if any(s["solo"] for m in (BUS_MIX, MAIN_MIX) for s in mixes[m][1:]):
            raise Refused("clear the solos in Mix 1 and Mix 2 first")
        moved = self._outputs_playing("mix1")
        keep = ("fader", "pan", "mute")
        self.snapshot_path.write_text(json.dumps({
            "bus": [{k: s[k] for k in keep} for s in mixes[BUS_MIX]],
            "main": [{k: s[k] for k in keep} for s in mixes[MAIN_MIX]],
            "returns": {str(m): [{k: mixes[m][n][k] for k in keep} for n in RETURN_STRIPS]
                        for m in range(1, N_MIXES)},
            "outputs": moved,
        }), encoding="utf-8")

        # 1. Mix 2 takes over Mix 1's balance (strips 1-30 and the mix output)
        self.copy_mix(BUS_MIX, MAIN_MIX, strips=[0, *range(1, RETURN_STRIPS[0])])
        # 2. return strips ready in Mix 2-4 before anything is routed to them
        for m in range(1, N_MIXES):
            for n, pan in zip(RETURN_STRIPS, (-30, 30)):
                self._apply(m, n, mixes[m][n], {"fader": RETURN_FADER, "pan": pan, "mute": False})
        # 3. Mix 1 becomes reverb-only: every strip fader down, output at unity
        for s in mixes[BUS_MIX][1:]:
            self._apply(BUS_MIX, s["ch"], s, {"fader": FADER_OFF, "mute": False})
        self._apply(BUS_MIX, 0, mixes[BUS_MIX][0], {"fader": 0, "mute": False})
        # 4. what played Mix 1 now plays Mix 2, then the returns are connected
        plan = {}
        for name, pair in moved:
            for dest, changes in self.router.plan_output(name, pair, "mix2").items():
                plan.setdefault(dest, []).extend(changes)
        if plan:
            self.routes.write(self.router, plan)
        self.routes.write(self.router, self._return_plan(True))
        return self.reverb_status()

    def disable_shared_reverb(self) -> dict:
        st = self.reverb_status()
        if not st.get("enabled"):
            return st
        self.routes.write(self.router, self._return_plan(False))
        snap = None
        if self.snapshot_path.exists():
            try:
                snap = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
            except ValueError:
                snap = None
        if snap:
            mixes = {m: self._mix(m) for m in range(N_MIXES)}
            for ch, want in enumerate(snap["bus"]):
                self._apply(BUS_MIX, ch, mixes[BUS_MIX][ch], want)
            for ch, want in enumerate(snap["main"]):
                self._apply(MAIN_MIX, ch, mixes[MAIN_MIX][ch], want)
            for m, pair in snap["returns"].items():
                for n, want in zip(RETURN_STRIPS, pair):
                    if int(m) != MAIN_MIX:
                        self._apply(int(m), n, mixes[int(m)][n], want)
            plan = {}
            for name, pair in snap["outputs"]:
                for dest, changes in self.router.plan_output(name, pair, "mix1").items():
                    plan.setdefault(dest, []).extend(changes)
            if plan:
                self.routes.write(self.router, plan)
            self.snapshot_path.unlink(missing_ok=True)
        return {**self.reverb_status(), "restored": bool(snap)}


# ---- HTTP -------------------------------------------------------------------

class MixCopy(BaseModel):
    source: int
    target: int


class MixClear(BaseModel):
    mix: int
    what: str


class SoloChange(BaseModel):
    mix: int
    channel: int
    on: bool


class SharedReverb(BaseModel):
    enabled: bool


def mount(app: FastAPI, console: Console):
    def run(fn):
        try:
            return fn()
        except (Refused, rt.Refused) as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    @app.post("/api/orion/mix-copy")
    def mix_copy(c: MixCopy):
        return {"ok": True, "changed": run(lambda: console.copy_mix(c.source, c.target))}

    @app.post("/api/orion/mix-clear")
    def mix_clear(c: MixClear):
        return {"ok": True, "changed": run(lambda: console.clear(c.mix, c.what))}

    @app.post("/api/orion/solo")
    def solo(s: SoloChange):
        if not 1 <= s.channel <= 32 or not 0 <= s.mix < N_MIXES:
            raise HTTPException(status_code=400, detail="no such strip")
        run(lambda: console.mixer.solo(s.mix, s.channel, s.on))
        return {"ok": True}

    @app.get("/api/orion/shared-reverb")
    def shared_reverb():
        return console.reverb_status()

    @app.post("/api/orion/shared-reverb")
    def set_shared_reverb(c: SharedReverb):
        return run(console.enable_shared_reverb if c.enabled else console.disable_shared_reverb)
