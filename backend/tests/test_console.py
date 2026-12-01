"""Console features on the simulated Orion: solo, copy mix, shared reverb."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import mock  # noqa: E402

C = TestClient(mock.app, base_url="http://127.0.0.1:8714")


def mixer(m):
    return C.get("/api/mixer").json()["current"][str(m)]


def routing():
    return C.get("/api/orion/routing").json()


def post(path, **body):
    return C.post(path, json=body)


def test_solo_mutes_the_rest_and_restores():
    post("/api/mix", mix=3, channel=4, mute=True)
    assert post("/api/orion/solo", mix=3, channel=2, on=True).status_code == 200
    post("/api/orion/solo", mix=3, channel=7, on=True)
    s = mixer(3)
    assert s[2]["solo"] and s[7]["solo"] and not s[2]["mute"] and s[5]["mute"] and not s[0]["mute"]
    assert post("/api/orion/mix-clear", mix=3, what="mute").status_code == 400
    assert post("/api/orion/mix-clear", mix=3, what="solo").json()["changed"] == 2
    s = mixer(3)
    assert not any(x["solo"] for x in s) and s[4]["mute"] and not s[5]["mute"]
    assert post("/api/orion/mix-clear", mix=3, what="mute").json()["changed"] == 1
    assert post("/api/orion/solo", mix=3, channel=0, on=True).status_code == 400


def test_copy_mix():
    post("/api/mix", mix=0, channel=6, fader=33, pan=-7, mute=True)
    assert post("/api/orion/mix-copy", source=0, target=2).status_code == 200
    a, b = mixer(0), mixer(2)
    assert all((x["fader"], x["pan"], x["mute"]) == (y["fader"], y["pan"], y["mute"]) for x, y in zip(a, b))
    assert b[6]["send"] == 96                      # sends are Mix 1 only and aren't copied
    assert post("/api/orion/mix-copy", source=0, target=2).json()["changed"] == 0
    assert post("/api/orion/mix-copy", source=1, target=1).status_code == 400
    post("/api/mix", mix=0, channel=6, mute=False)


def test_shared_reverb_roundtrip():
    before = {m: mixer(m) for m in range(4)}
    out_before = routing()["outputs"]
    st = C.get("/api/orion/shared-reverb").json()
    assert st["available"] and not st["enabled"] and st["can_enable"]

    st = post("/api/orion/shared-reverb", enabled=True).json()
    assert st["enabled"] and st["has_snapshot"]
    bus, main = mixer(0), mixer(1)
    assert all(s["fader"] == 90 and not s["mute"] for s in bus[1:]) and bus[0]["fader"] == 0
    assert [s["send"] for s in bus] == [s["send"] for s in before[0]]       # sends untouched
    assert all((main[c]["fader"], main[c]["pan"]) == (before[0][c]["fader"], before[0][c]["pan"])
               for c in range(1, 31))
    r = routing()
    assert [s.get("role") for s in r["strips"][30:]] == ["reverb_return"] * 2
    assert r["strips"][30]["per_mix"] == ["mute", "mix1:L", "mix1:L", "mix1:L"]
    for m in (1, 2, 3):
        assert (mixer(m)[31]["pan"], mixer(m)[32]["pan"]) == (-30, 30) and not mixer(m)[31]["mute"]
    outs = {o["name"]: o["pairs"][0]["source"] for o in r["outputs"]}
    assert outs["monitor_a"] == "mix2" and outs["headphone_2"] == "mix3"    # only Mix 1 listeners moved
    assert post("/api/orion/routing/strip-input", strip=31, source="preamp:1").status_code == 400

    st = post("/api/orion/shared-reverb", enabled=False).json()
    assert not st["enabled"] and st["restored"] and not st["has_snapshot"]
    assert {m: mixer(m) for m in range(4)} == before
    assert routing()["outputs"] == out_before
    assert routing()["strips"][30]["per_mix"] == ["mute"] * 4


def test_shared_reverb_needs_free_return_strips():
    post("/api/orion/routing/strip-input", strip=32, source="adat:9")
    st = C.get("/api/orion/shared-reverb").json()
    assert not st["can_enable"] and "31 and 32" in st["reason"]
    assert post("/api/orion/shared-reverb", enabled=True).status_code == 400
    post("/api/orion/routing/strip-input", strip=32, source="mute")
