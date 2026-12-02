"""Offline tests: mock API contract, and that the real server wrapper imports and
exposes the endpoints the app depends on (no device needed)."""
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import mock  # noqa: E402

APP_ENDPOINTS = {
    ("GET", "/api/orion/health"), ("GET", "/api/state"), ("GET", "/api/stream"),
    ("GET", "/api/mixer"), ("POST", "/api/mix"), ("POST", "/api/mixer-select"),
    ("GET", "/api/auraverb"), ("POST", "/api/auraverb"),
    ("POST", "/api/bus"), ("POST", "/api/bus-toggle"),
    ("GET", "/api/orion/inputs"), ("POST", "/api/orion/preamp"),
    ("POST", "/api/orion/digital-gain"), ("POST", "/api/orion/link"),
    ("GET", "/api/afx/memorycat-test"), ("POST", "/api/afx/memorycat-test/chain"),
    ("POST", "/api/afx/memorycat-test/parameters"), ("POST", "/api/afx/link"),
    ("GET", "/api/orion/routing"), ("POST", "/api/orion/routing/strip-input"),
    ("POST", "/api/orion/routing/strip-fx"), ("POST", "/api/orion/routing/output"),
    ("POST", "/api/orion/routing/strip-rec"), ("POST", "/api/orion/routing/record"),
    ("POST", "/api/orion/routing/record-follow"),
    ("POST", "/api/mix-solo"), ("POST", "/api/orion/solo"), ("POST", "/api/orion/mix-copy"),
    ("POST", "/api/orion/mix-clear"), ("GET", "/api/orion/shared-reverb"),
    ("POST", "/api/orion/shared-reverb"),
    ("GET", "/api/orion/sessions"), ("POST", "/api/orion/sessions/save"),
    ("POST", "/api/orion/sessions/recall"), ("POST", "/api/orion/sessions/delete"),
    ("GET", "/api/orion/effects"), ("POST", "/api/orion/effects/experimental"),
    ("POST", "/api/orion/effects/name"),
    ("GET", "/api/orion/probe"), ("POST", "/api/orion/probe/start"),
    ("POST", "/api/orion/probe/mark"), ("POST", "/api/orion/probe/stop"),
    ("GET", "/api/orion/probe/analyze"),
    ("GET", "/api/orion/effect-params"), ("POST", "/api/orion/effect-params"),
    ("GET", "/api/orion/afx-panels"), ("GET", "/api/orion/afx-panel"), ("GET", "/api/orion/afx-art/{path:path}"),
}


def _routes(app):
    return {(m, r.path) for r in app.routes for m in getattr(r, "methods", ())}


def test_mock_covers_app_endpoints():
    assert APP_ENDPOINTS <= _routes(mock.app)


def test_mock_mix_roundtrip_and_validation():
    c = TestClient(mock.app, base_url="http://127.0.0.1:8714")
    assert c.post("/api/mix", json={"mix": 1, "channel": 3, "fader": 12,
                                    "pan": -40, "mute": True}).status_code == 200
    strip = c.get("/api/mixer").json()["current"]["1"][3]
    assert (strip["fader"], strip["pan"], strip["mute"]) == (12, -30, True)
    # reverb send only exists on Mix 1 input strips, as on the hardware
    assert c.post("/api/mix", json={"mix": 1, "channel": 3, "send": 10}).status_code == 400
    assert c.post("/api/mix", json={"mix": 0, "channel": 0, "send": 10}).status_code == 400
    assert c.post("/api/mix", json={"mix": 0, "channel": 3, "send": 10}).status_code == 200


def test_mock_reverb_and_meters():
    c = TestClient(mock.app, base_url="http://127.0.0.1:8714")
    assert c.post("/api/auraverb", json={"mix": 0, "param": "reverb_time",
                                         "value": 70}).status_code == 200
    assert c.get("/api/auraverb").json()["current"][0]["params"]["reverb_time"] == 70
    c.post("/api/mixer-select", json={"mix": 2})
    meters = c.get("/api/state").json()["mixer_meters"]
    assert meters["mix"] == 2 and len(meters["strips"]) == 32


def test_real_wrapper_exposes_app_endpoints():
    os.environ["ANTELOPE_PROFILE"] = "orion_studio_sc.json"
    from orion_backend import real
    server = real.build_app()   # imports Antelope-Ctl; does not start the device thread
    assert APP_ENDPOINTS <= _routes(server.app)
    health = TestClient(server.app, base_url="http://127.0.0.1:8714").get("/api/orion/health").json()
    assert health["backend"] == "real" and health["online"] is False
    assert health["reason"] in {"not_found", "held_by_vendor_service", "connecting"}
    info = TestClient(server.app, base_url="http://127.0.0.1:8714").get("/api/orion/inputs").json()
    assert info["preamps"] == 12 and isinstance(info["links"], dict)
