"""Meter finder: look for effect gain-reduction telemetry in the Orion's own reports.

Nobody has decoded where the Orion reports a plugin's gain reduction. The
device already streams two report types that the app reads anyway: the 0x73
state report (every loop) and the 0x75 meter bank (twice a second).
Antelope-Ctl only exposes slices of them. This module keeps the FULL reports
in a short ring buffer while recording is on, lets the owner mark phases
("signal, no compression", "heavy compression", ...), and ranks the bytes
whose values separate those phases.

Read-only: it wraps two of Antelope-Ctl's parsing hooks to see reports the
device thread already received. It sends nothing to the Orion.
"""
from __future__ import annotations

import statistics
import threading
import time
from collections import deque

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

MAX_SECONDS = 120
_lock = threading.Lock()


class Recorder:
    def __init__(self):
        self.recording = False
        self.phase: str | None = None
        self.samples: deque = deque(maxlen=20000)   # (t, phase, kind, bytes)

    def add(self, kind: str, data) -> None:
        if not self.recording or self.phase is None or data is None:
            return
        with _lock:
            self.samples.append((time.monotonic(), self.phase, kind, bytes(data)))

    def start(self):
        with _lock:
            self.samples.clear()
            self.recording, self.phase = True, None

    def mark(self, phase: str):
        clean = phase.strip()[:40]
        if not clean:
            raise ValueError("give the phase a name")
        with _lock:
            self.phase = clean

    def stop(self):
        with _lock:
            self.recording, self.phase = False, None

    def status(self) -> dict:
        with _lock:
            counts: dict[str, dict[str, int]] = {}
            for _, ph, kind, _ in self.samples:
                counts.setdefault(ph, {}).setdefault(kind, 0)
                counts[ph][kind] += 1
            return {"recording": self.recording, "phase": self.phase, "counts": counts}

    def analyze(self, a: str, b: str, top: int = 25) -> dict:
        """Bytes whose values differ most between phases a and b, relative to
        how much they wobble within each phase (a crude separation score)."""
        with _lock:
            samples = list(self.samples)
        out = {}
        for kind in sorted({k for _, _, k, _ in samples}):
            pa = [d for _, ph, k, d in samples if k == kind and ph == a]
            pb = [d for _, ph, k, d in samples if k == kind and ph == b]
            if len(pa) < 3 or len(pb) < 3:
                continue
            n = min(min(map(len, pa)), min(map(len, pb)))
            ranked = []
            for i in range(16, n):    # bytes 0..15 are header/selector
                va, vb = [d[i] for d in pa], [d[i] for d in pb]
                ma, mb = statistics.fmean(va), statistics.fmean(vb)
                if ma == mb:
                    continue
                spread = statistics.pstdev(va) + statistics.pstdev(vb) + 0.5
                ranked.append({"offset": i, "mean_a": round(ma, 1), "mean_b": round(mb, 1),
                               "range_a": [min(va), max(va)], "range_b": [min(vb), max(vb)],
                               "score": round(abs(ma - mb) / spread, 2)})
            ranked.sort(key=lambda r: -r["score"])
            out[kind] = {"samples": [len(pa), len(pb)], "bytes": ranked[:top]}
        return {"a": a, "b": b, "reports": out}


RECORDER = Recorder()


def install(server) -> bool:
    """Wrap Antelope-Ctl's per-report hooks so full reports reach RECORDER."""
    dev = server.DEV
    if getattr(dev, "_orion_probe", False):
        return True
    parse = getattr(dev, "_parse_mixer_meters", None)      # called with every 0x73 report
    read_meter = getattr(dev, "_read_meter", None)          # returns each 0x75 bank
    if parse is None or read_meter is None:
        return False

    def parse_wrapped(state, *a, **k):
        RECORDER.add("state_0x73", state)
        return parse(state, *a, **k)

    def read_meter_wrapped(*a, **k):
        data = read_meter(*a, **k)
        RECORDER.add("meter_0x75", data)
        return data

    dev._parse_mixer_meters = parse_wrapped
    dev._read_meter = read_meter_wrapped
    dev._orion_probe = True
    return True


class Phase(BaseModel):
    name: str


def mount(app: FastAPI, available: bool = True):
    def need():
        if not available:
            raise HTTPException(status_code=400, detail="The meter finder only works with a real Orion.")

    @app.get("/api/orion/probe")
    def probe_status():
        return {"available": available, **RECORDER.status()}

    @app.post("/api/orion/probe/start")
    def probe_start():
        need()
        RECORDER.start()
        return RECORDER.status()

    @app.post("/api/orion/probe/mark")
    def probe_mark(p: Phase):
        need()
        try:
            RECORDER.mark(p.name)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        return RECORDER.status()

    @app.post("/api/orion/probe/stop")
    def probe_stop():
        RECORDER.stop()
        return RECORDER.status()

    @app.get("/api/orion/probe/analyze")
    def probe_analyze(a: str, b: str, top: int = 25):
        return RECORDER.analyze(a, b, max(1, min(top, 200)))


def mount_state_replies(app: FastAPI, rack_state, driver):
    """GET /api/orion/probe/state-reply?channel&slot&n: ask the Orion for one
    effect copy's state (the same read the rack already does) and return the
    WHOLE reply, to find meter values after the parameter block. Experimental,
    like every effect read."""
    from . import afx_ext

    @app.get("/api/orion/probe/state-reply")
    def state_reply(channel: int, slot: int, n: int = 0):
        if not afx_ext.settings()["experimental_effects"]:
            raise HTTPException(status_code=400, detail='Turn on "Allow all effects" first.')
        try:
            entry = rack_state()["channels"][str(channel)][slot]
        except (KeyError, IndexError, TypeError):
            raise HTTPException(status_code=400, detail="no such slot") from None
        if not entry or not entry.get("type"):
            raise HTTPException(status_code=400, detail="that slot is empty")
        t, i = entry["type"], entry["instance"]
        try:
            driver.read(t, i, max(0, min(n, 64)))
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None
        when, data = driver.last_replies[(t, i)]
        return {"type": t, "instance": i, "time": when, "hex": data.hex()}
