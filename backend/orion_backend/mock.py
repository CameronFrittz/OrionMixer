"""Mock mode: a simulated Orion Studio SC speaking the same HTTP API as the real
device server (Antelope-Ctl webui/server.py). Used for UI work without
hardware, CI, and screenshots. Only the endpoints the app uses are mocked;
value ranges and encodings follow the Orion profile:

  mixer fader  raw dB attenuation 0..90   (0 = unity)
  mixer pan    -30..+30
  reverb send  0..96 inverted              (0 = unity, 96 = -inf), Mix 1 only
  bus level    0..96 inverted              (0 = 0 dB, 96 = silent)
  meters       raw 0..96 inverted          (96 = silence)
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

from . import ALLOWED_ORIGINS, __version__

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
        self.reverb = [{"params": {p: 50 for p in REVERB_PARAMS},
                        "enabled": m == 0, "wet": None} for m in range(N_MIXES)]
        self.buses = [{"bus": b, "name": n, "label": l, "level": 20,
                       "dim": False, "mute": False, "mute_ambiguous": False,
                       "mono": False} for b, n, l in BUSES]
        # a few strips carry "signal" so meters move
        self.active = {1: 0.8, 2: 0.7, 5: 0.5, 6: 0.5, 9: 0.35, 17: 0.6, 18: 0.6}

    def _meter_raw(self, ch: int, t: float) -> int:
        amp = self.active.get(ch)
        if not amp:
            return 96
        level = amp * (0.55 + 0.45 * abs(math.sin(t * (1.3 + ch * 0.17))))
        level *= random.uniform(0.85, 1.0)
        return max(0, min(96, round(96 - level * 96)))

    def snapshot(self) -> dict:
        t = time.time()
        with self.lock:
            strips = [{"ch": ch, "raw": (r := self._meter_raw(ch, t)), "silence": r >= 96}
                      for ch in range(1, N_STRIPS + 1)]
            return {
                "online": True,
                "ts": t,
                "mock": True,
                "buses": [dict(b) for b in self.buses],
                "mixer_meters": {"mix": self.selected_mix, "strips": strips,
                                 "raw_range": [0, 96], "silence_raw": 96,
                                 "noise_floor_raw": None},
                "sample_rate_idx": 2,
                "rb_ver": 1,
            }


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


def run(port: int):
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
