"""Sessions on the simulated Orion: save, change everything, recall."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import mock  # noqa: E402

C = TestClient(mock.app, base_url="http://127.0.0.1:8714")


def post(path, **body):
    return C.post(path, json=body)


def snapshot():
    st = C.get("/api/state").json()
    routing = C.get("/api/orion/routing").json()
    return {
        "mixer": C.get("/api/mixer").json()["current"],
        "strips": [(s["input"], s["fx"], s["rec"]) for s in routing["strips"]],
        "outputs": routing["outputs"],
        "record": routing["record"],
        "pre": [{k: c[k] for k in ("mode", "gain", "phase_invert")} for c in st["channels"]],
        "adat": st["adat"],
        "links": C.get("/api/orion/inputs").json()["links"],
        "reverb": C.get("/api/auraverb").json()["current"][0],
    }


def test_save_change_recall_roundtrip():
    post("/api/orion/link", bank="preamp", pair=4, enabled=True)
    before = snapshot()
    saved = post("/api/orion/sessions/save", name="Tracking: drums", ui={"stripNames": {"2": "Kick"}})
    assert saved.status_code == 200
    assert [s["name"] for s in C.get("/api/orion/sessions").json()["sessions"]] == ["Tracking: drums"]

    # change a bit of everything
    post("/api/mix", mix=0, channel=3, fader=40, pan=20, mute=True, send=5)
    post("/api/mix", mix=2, channel=0, fader=12)
    post("/api/orion/routing/strip-input", strip=4, source="adat:2")
    post("/api/orion/routing/strip-fx", strip=6, enabled=True)
    post("/api/orion/routing/output", output="headphone_1", pair=0, source="mix4")
    post("/api/orion/routing/record", channel=20, source="mix1:L")
    post("/api/orion/preamp", channel=1, mode="line")           # 38 dB -> clamped to 20
    post("/api/orion/preamp", channel=6, gain=55, phase_invert=True)
    post("/api/orion/link", bank="preamp", pair=4, enabled=False)
    post("/api/orion/link", bank="adat", pair=2, enabled=True)
    post("/api/orion/digital-gain", bank="adat", channel=9, gain=7)
    post("/api/auraverb", mix=0, param="reverb_time", value=88)
    post("/api/auraverb", mix=0, enabled=False)
    post("/api/orion/preamp", channel=7, phantom=True)          # 48V on now, off in the session
    assert snapshot() != before

    r = post("/api/orion/sessions/recall", name="Tracking: drums", ui={"stripNames": {}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ui"] == {"stripNames": {"2": "Kick"}}
    assert all(body["changed"][k] > 0 for k in ("mixer", "routing", "inputs", "reverb"))
    assert snapshot() == before
    # recall never touches 48V on a channel that stays in mic mode
    assert C.get("/api/state").json()["channels"][7]["phantom"] is True
    post("/api/orion/preamp", channel=7, phantom=False)

    # the state from just before the recall was kept, and can be recalled too
    names = {s["name"]: s for s in C.get("/api/orion/sessions").json()["sessions"]}
    assert names["Before last recall"]["auto"] is True
    assert post("/api/orion/sessions/recall", name="Before last recall").status_code == 200
    after_undo = snapshot()
    assert after_undo["pre"][6]["gain"] == 55 and after_undo["mixer"]["0"][3]["fader"] == 40
    post("/api/orion/sessions/recall", name="Tracking: drums")
    assert snapshot() == before


def test_recall_reports_48v_instead_of_switching_it_on():
    post("/api/orion/preamp", channel=9, phantom=True)
    post("/api/orion/sessions/save", name="with phantom")
    post("/api/orion/preamp", channel=9, phantom=False)
    body = post("/api/orion/sessions/recall", name="with phantom").json()
    assert any("Preamp 10 had 48V on" in n for n in body["notes"])
    assert C.get("/api/state").json()["channels"][9]["phantom"] is False


def test_refusals_and_delete():
    assert post("/api/orion/sessions/save", name="   ").status_code == 400
    assert post("/api/orion/sessions/recall", name="nope").status_code == 400
    post("/api/orion/solo", mix=1, channel=3, on=True)
    assert post("/api/orion/sessions/save", name="soloed").status_code == 400
    assert post("/api/orion/sessions/recall", name="with phantom").status_code == 400
    post("/api/orion/mix-clear", mix=1, what="solo")
    assert post("/api/orion/sessions/delete", name="with phantom").status_code == 200
    assert "with phantom" not in [s["name"] for s in C.get("/api/orion/sessions").json()["sessions"]]
