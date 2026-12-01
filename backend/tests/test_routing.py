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
    # all four mixes, plus the computer record channel that follows the strip
    assert set(plan) == {D[d] for d in routing.MIX_DESTS} | {D["com_rec"]}
    assert all(ch == [(4, "adat:3")] for ch in plan.values())
    assert R.plan_strip_input(rec, 1, "preamp:7") == {
        D["afx_in"]: [(0, "preamp:7")], D["com_rec"]: [(0, "preamp:7")]}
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


def step(rec, plan):
    rec.update(R.apply(rec, plan))
    return R.view(rec)


def test_record_follows_strip_input_and_prints_inserts():
    rec = fresh()
    v = R.view(rec)
    assert v["strips"][1]["rec"] == "dry" and v["record"][1]["source"] == "strip"
    assert v["strips"][0]["rec"] == "dry"            # strip 1 has inserts but records its input
    assert v["strips"][14]["rec"] == "follow"        # computer playback is never auto-recorded
    # changing a following strip's input re-points its record channel in the same change
    plan = R.plan_strip_input(rec, 2, "adat:5")
    assert plan[D["com_rec"]] == [(1, "adat:5")]
    assert step(rec, plan)["strips"][1]["rec"] == "dry"
    # ...to computer playback: the record channel goes quiet instead of looping back
    v = step(rec, R.plan_strip_input(rec, 2, "compplay:9"))
    assert v["strips"][1]["rec"] == "follow" and v["record"][1]["label"] == "None"
    v = step(rec, R.plan_strip_input(rec, 2, "preamp:2"))
    assert v["strips"][1]["rec"] == "dry"
    # print effects on strip 1, then removing the inserts falls back to the input
    v = step(rec, R.plan_strip_rec(rec, 1, "wet"))
    assert v["strips"][0]["rec"] == "wet" and v["record"][0]["label"] == "AFX 1"
    assert D["com_rec"] not in R.plan_strip_input(rec, 1, "preamp:7")   # wet stays on AFX out
    v = step(rec, R.plan_strip_fx(rec, 1, False))
    assert v["strips"][0]["rec"] == "dry"
    with pytest.raises(routing.Refused):
        R.plan_strip_rec(rec, 2, "wet")               # no inserts on strip 2


def test_record_custom_sources_and_follow_all():
    rec = fresh()
    step(rec, R.plan_record(rec, 31, "mix1:L"))
    v = step(rec, R.plan_record(rec, 32, "mix1:R"))
    assert v["strips"][30]["rec"] == "other" and v["record"][31]["source"] == "mix1:R"
    assert D["com_rec"] not in R.plan_strip_input(rec, 31, "preamp:4")   # custom is left alone
    v = step(rec, R.plan_strip_rec(rec, 3, "off"))
    assert v["strips"][2]["rec"] == "off"
    v = step(rec, R.plan_record_follow_all(rec))
    assert v["strips"][2]["rec"] == "dry" and v["strips"][30]["rec"] == "follow"
    assert v["strips"][12]["rec"] == "dry" and v["record"][12]["label"] == "S/PDIF L"
    assert R.plan_record_follow_all(rec) == {}
    for bad in [(0, "mute"), (33, "mute"), (1, "afx:2"), (1, "osc:1")]:
        with pytest.raises(routing.Refused):
            R.plan_record(rec, *bad)
