"""Sessions: save the whole console under a name and recall it later, like
UA Console sessions. Shared by the real and mock backends.

A session holds the four mixes (fader, pan, mute, reverb send), all routing
the app manages (strip inputs, insert wiring, outputs, send-to-computer),
preamp mode / gain / polarity and pair links, ADAT and S/PDIF gain, the
Gazelle Reverb settings, and the app's own names for strips and mixes.

Recall only uses the same confirmed writes as the rest of the app, and is
deliberately careful:
* 48V is never switched ON by a recall. (It is switched off when a preamp
  leaves mic mode, as always.) Differences are reported instead.
* Output levels, dim and mute are not part of a session.
* Effects loaded in the AFX rack are not restored (routing through them is).
* The current state is saved as an automatic backup first, so a recall can
  be undone.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import console as con
from . import inputs as inp
from . import routing as rt

BACKUP = "Before last recall"
ROUTED = (*rt.MIX_DESTS, "afx_in", rt.REC_DEST, *rt.OUTPUTS)
STRIP_FIELDS = ("fader", "pan", "mute")


class Refused(ValueError):
    pass


class ReverbDriver:
    """current() -> {"params": {...}, "enabled": bool} or None; set() writes
    one confirmed Mix 1 reverb change."""

    def current(self): ...
    def set(self, *, param=None, value=None, enabled=None) -> None: ...


class Sessions:
    def __init__(self, console: con.Console, rules: inp.InputRules, inputs: inp.InputDriver,
                 reverb: ReverbDriver):
        self.console, self.rules, self.inputs, self.reverb = console, rules, inputs, reverb
        self.dir = con.state_dir() / "sessions"
        self.dir.mkdir(parents=True, exist_ok=True)

    # ---- files
    def _path(self, name: str) -> Path:
        clean = re.sub(r"[^\w \-]", "_", name.strip())[:60].strip()
        if not clean:
            raise Refused("give the session a name")
        return self.dir / f"{clean}.json"

    def list(self) -> list[dict]:
        out = []
        for p in self.dir.glob("*.json"):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                out.append({"name": d["name"], "saved": d["saved"], "auto": bool(d.get("auto"))})
            except (ValueError, KeyError, OSError):
                continue
        return sorted(out, key=lambda s: (s["auto"], -s["saved"]))

    def load(self, name: str) -> dict:
        p = self._path(name)
        if not p.exists():
            raise Refused(f"no session named {name!r}")
        return json.loads(p.read_text(encoding="utf-8"))

    def delete(self, name: str):
        self._path(name).unlink(missing_ok=True)

    # ---- capture
    def capture(self, ui: dict | None = None) -> dict:
        c, r = self.console, self.console.router
        mixes = {m: c._mix(m) for m in range(con.N_MIXES)}
        if any(s["solo"] for slots in mixes.values() for s in slots[1:]):
            raise Refused("clear the solos first; solo is muting the other strips")
        records = c.routes.records()
        missing = [d for d in ROUTED if records.get(r.dest_id[d]) is None]
        if missing:
            raise Refused("routing hasn't been read from the Orion yet")
        channels = self.inputs.channels()
        if len(channels) < self.rules.n_preamp:
            raise Refused("preamp state hasn't been read from the Orion yet")
        return {
            "version": 1,
            "mixer": {str(m): [{k: s[k] for k in (*STRIP_FIELDS, "send")} for s in slots]
                      for m, slots in mixes.items()},
            "routing": {d: [r.decode(p) for p in records[r.dest_id[d]]] for d in ROUTED},
            "inputs": {"channels": channels, "digital": self.inputs.digital(),
                       "links": self.inputs.links() or {}},
            "reverb": self.reverb.current(),
            "ui": ui or {},
        }

    def save(self, name: str, ui: dict | None = None, auto: bool = False) -> dict:
        data = {"name": name.strip(), "saved": time.time(), "auto": auto, **self.capture(ui)}
        self._path(name).write_text(json.dumps(data), encoding="utf-8")
        return {"name": data["name"], "saved": data["saved"], "auto": auto}

    # ---- recall
    def recall(self, name: str, ui: dict | None = None) -> dict:
        want = self.load(name)
        if name.strip() != BACKUP:
            self.save(BACKUP, ui, auto=True)   # also refuses while solos are active
        notes: list[str] = []
        changed = {"inputs": self._recall_inputs(want.get("inputs") or {}, notes),
                   "mixer": self._recall_mixer(want.get("mixer") or {}),
                   "routing": self._recall_routing(want.get("routing") or {}, notes),
                   "reverb": self._recall_reverb(want.get("reverb"))}
        notes.append("Effects in the rack and output levels aren't part of a session.")
        return {"ok": True, "name": want["name"], "changed": changed, "notes": notes,
                "ui": want.get("ui") or {}}

    def _recall_mixer(self, saved: dict) -> int:
        c, n = self.console, 0
        for m in range(con.N_MIXES):
            cur, slots = c._mix(m), saved.get(str(m)) or []
            for ch, s in enumerate(slots[:33]):
                fields = {k: s[k] for k in STRIP_FIELDS if k in s}
                if m == 0 and ch > 0 and "send" in s:      # the send only exists on Mix 1 strips
                    fields["send"] = s["send"]
                n += c._apply(m, ch, cur[ch], fields)
        return n

    def _recall_routing(self, saved: dict, notes: list[str]) -> int:
        c, r = self.console, self.console.router
        records, plan = c.routes.records(), {}
        for d, keys in saved.items():
            dest = r.dest_id.get(d)
            if d not in ROUTED or dest is None or records.get(dest) is None:
                continue
            cur = [r.decode(p) for p in records[dest]]
            changes = [(i, k) for i, k in enumerate(keys[:len(cur)])
                       if k != cur[i] and not k.startswith("raw:")]
            if changes:
                plan[dest] = changes
        if plan:
            c.routes.write(r, plan)
        return sum(len(v) for v in plan.values())

    def _recall_inputs(self, saved: dict, notes: list[str]) -> int:
        rules = self.rules
        cur = {c["ch"]: c for c in self.inputs.channels()}
        links = self.inputs.links() or {}
        want_links = saved.get("links") or {}
        ops, relink = [], []
        pre = {c["ch"]: c for c in saved.get("channels") or [] if c["ch"] in cur}
        # link flags: unlink a pair whose link or modes change, relink at the end
        for pair, linked in enumerate(links.get("preamp") or []):
            want = bool((want_links.get("preamp") or [])[pair:pair + 1] == [True])
            chs = (pair * 2, pair * 2 + 1)
            mode_change = any(ch in pre and pre[ch]["mode"] != cur[ch]["mode"] for ch in chs)
            if linked and (not want or mode_change):
                ops.append(("link", "preamp", pair, False))
            if want and (not linked or mode_change):
                relink.append(("link", "preamp", pair, True))
        state = [dict(cur[ch]) for ch in sorted(cur)]
        for ch, s in sorted(pre.items()):
            try:
                ops += inp.plan_preamp(
                    rules, state, None, ch,
                    mode=s["mode"] if s["mode"] != cur[ch]["mode"] else None,
                    gain=s["gain"] if s["gain"] != cur[ch]["gain"] or s["mode"] != cur[ch]["mode"] else None,
                    phase_invert=s["phase_invert"] if s["phase_invert"] != cur[ch]["phase_invert"] else None)
            except inp.Refused as e:
                notes.append(f"Preamp {ch + 1}: {e}")
            if s.get("phantom") and not cur[ch]["phantom"]:
                notes.append(f"Preamp {ch + 1} had 48V on in this session. Turn it on yourself if you need it.")
        digital = self.inputs.digital()
        for bank in ("adat", "spdif"):
            now = {d["ch"]: d["gain"] for d in digital.get(bank) or []}
            for d in (saved.get("digital") or {}).get(bank) or []:
                if d["ch"] in now and now[d["ch"]] != d["gain"]:
                    try:
                        ops += inp.plan_digital_gain(rules, None, bank, d["ch"], d["gain"])
                    except inp.Refused as e:
                        notes.append(f"{bank.upper()} {d['ch'] + 1}: {e}")
            for pair, linked in enumerate(links.get(bank) or []):
                want = (want_links.get(bank) or [])[pair:pair + 1]
                if want and bool(want[0]) != bool(linked):
                    relink.append(("link", bank, pair, bool(want[0])))
        ops += relink
        if ops:
            self.inputs.execute(ops)
        return len(ops)

    def _recall_reverb(self, saved) -> int:
        cur = self.reverb.current()
        if not saved or not cur:
            return 0
        n = 0
        for p, v in (saved.get("params") or {}).items():
            if p in cur["params"] and cur["params"][p] != v:
                self.reverb.set(param=p, value=v)
                n += 1
        if saved.get("enabled") is not None and bool(saved["enabled"]) != bool(cur["enabled"]):
            self.reverb.set(enabled=bool(saved["enabled"]))
            n += 1
        return n


# ---- HTTP -------------------------------------------------------------------

class SessionRequest(BaseModel):
    name: str
    ui: dict | None = None


def mount(app: FastAPI, sessions: Sessions):
    def run(fn):
        try:
            return fn()
        except (Refused, con.Refused, rt.Refused, inp.Refused) as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    @app.get("/api/orion/sessions")
    def list_sessions():
        return {"sessions": sessions.list()}

    @app.post("/api/orion/sessions/save")
    def save(r: SessionRequest):
        return run(lambda: sessions.save(r.name, r.ui))

    @app.post("/api/orion/sessions/recall")
    def recall(r: SessionRequest):
        return run(lambda: sessions.recall(r.name, r.ui))

    @app.post("/api/orion/sessions/delete")
    def delete(r: SessionRequest):
        run(lambda: sessions.delete(r.name))
        return {"ok": True}
