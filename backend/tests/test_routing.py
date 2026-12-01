"""UA-style routing planner against the real Orion profile, and the mock API."""
import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import ensure_vendor_on_path, mock_routing, routing, vendor_root  # noqa: E402

ensure_vendor_on_path()
PROFILE = json.loads((vendor_root() / "profiles" / "orion_studio_sc.json").read_text(encoding="utf-8"))
R = routing.Router(PROFILE)
D = R.dest_id


def fresh():
    return mock_routing.MockRouting(R).records_copy()


def test_codec_roundtrip():
    for key in ["preamp:1", "preamp:12", "adat:16", "spdif:R", "compplay:24", "mix3:L", "afx:32", "mute"]:
        assert R.decode(R.encode(key)) == key
    for bad in ["preamp:13", "compplay:25", "adat:0", "nonsense:1", "preamp"]:
        with pytest.raises(routing.Refused):
            R.encode(bad)


def test_view_of_default_layout():
    v = R.view(fresh())
    assert v["available"] and len(v["strips"]) == 32
    s1, s2 = v["strips"][0], v["strips"][1]
    assert s1["fx"] and s1["input"] == "preamp:1" and s1["name"] == "Pre 1"
    assert not s2["fx"] and s2["input"] == "preamp:2"
    outs = {o["name"]: o for o in v["outputs"]}
    assert outs["monitor_a"]["pairs"][0]["source"] == "mix1"
    assert outs["headphone_1"]["pairs"][0]["source"] == "mix2"
    assert outs["line_out"]["pairs"][0]["source"] == "compplay:1-2"
    assert len(outs["line_out"]["pairs"]) == 8


def test_strip_input_writes_all_four_mixes_or_afx_in():
    rec = fresh()
    plan = R.plan_strip_input(rec, 5, "adat:3")
    assert set(plan) == {D[d] for d in routing.MIX_DESTS}
    assert all(ch == [(4, "adat:3")] for ch in plan.values())
    assert R.plan_strip_input(rec, 1, "preamp:7") == {D["afx_in"]: [(0, "preamp:7")]}
    for bad in ["mix1:L", "afx:3", "osc:1"]:
        with pytest.raises(routing.Refused):
            R.plan_strip_input(rec, 5, bad)
    with pytest.raises(routing.Refused):
        R.plan_strip_input(rec, 33, "preamp:1")


def test_fx_wiring_on_and_off_preserves_input():
    rec = fresh()
    plan = R.plan_strip_fx(rec, 3, True)
    assert list(plan)[0] == D["afx_in"]   # feed the effect before the mix listens to it
    rec.update(R.apply(rec, plan))
    s = R.view(rec)["strips"][2]
    assert s["fx"] and s["input"] == "preamp:3"
    rec.update(R.apply(rec, R.plan_strip_fx(rec, 3, False)))
    s = R.view(rec)["strips"][2]
    assert not s["fx"] and s["input"] == "preamp:3"
    assert R.plan_strip_fx(rec, 3, False) == {}


def test_output_pairs():
    rec = fresh()
    rec.update(R.apply(rec, R.plan_output("headphone_2", 0, "compplay:3-4")))
    rec.update(R.apply(rec, R.plan_output("line_out", 7, "mix4")))
    outs = {o["name"]: o for o in R.view(rec)["outputs"]}
    assert outs["headphone_2"]["pairs"][0]["source"] == "compplay:3-4"
    assert outs["line_out"]["pairs"][7]["source"] == "mix4"
    for args in [("headphone_2", 1, "mix1"), ("monitor_a", 0, "compplay:2-3"), ("com_rec", 0, "mix1")]:
        with pytest.raises(routing.Refused):
            R.plan_output(*args)


def test_mock_http():
    app = FastAPI()
    mock_routing.mount(app)
    c = TestClient(app)
    r = c.post("/api/orion/routing/strip-input", json={"strip": 2, "source": "compplay:5"})
    assert r.status_code == 200 and r.json()["strips"][1]["input"] == "compplay:5"
    r = c.post("/api/orion/routing/strip-fx", json={"strip": 2, "enabled": True})
    assert r.json()["strips"][1]["fx"]
    r = c.post("/api/orion/routing/output", json={"output": "monitor_b", "source": "mix4"})
    assert r.json()["outputs"][1]["pairs"][0]["source"] == "mix4"
    assert c.post("/api/orion/routing/strip-input", json={"strip": 2, "source": "mix1:L"}).status_code == 400
