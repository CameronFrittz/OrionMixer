"""Routing against a layout read from a real Orion Studio SC (2026-12-01), set up in
Antelope's Launcher: each mix routed differently, Mix 1 running through AFX 1/2 to
Monitor A, and DAW 1/2 through AFX 13/14 to line outs."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import ensure_vendor_on_path, routing, vendor_root  # noqa: E402

ensure_vendor_on_path()
R = routing.Router(json.loads(
    (vendor_root() / "profiles" / "orion_studio_sc.json").read_text(encoding="utf-8")))
D = R.dest_id
S1 = "surround:1"


def group(n, filled):
    keys = ["mute"] * n
    for ch, key in filled.items():
        keys[ch - 1] = key
    return [R.encode(k) for k in keys]


def real():
    pre = {i: f"preamp:{i}" for i in range(1, 10)}
    daw = {13: "compplay:1", 14: "compplay:2", 15: "compplay:3", 16: "compplay:4"}
    return {
        D["mix_ch1"]: group(32, {**pre, **daw}),
        D["mix_ch2"]: group(32, {1: "preamp:4"}),
        D["mix_ch3"]: group(32, {**{i: f"preamp:{i}" for i in range(1, 7)},
                                 **{i: S1 for i in [7, 8, 9, 10, *range(13, 33)]}}),
        D["mix_ch4"]: group(32, {1: "preamp:9", 2: "preamp:10", 3: "preamp:11", 4: "preamp:12",
                                 **{i: S1 for i in [5, 6, 7, 8, 9, 10, *range(13, 33)]}}),
        D["afx_in"]: group(32, {1: "mix1:L", 2: "mix1:R", 3: "preamp:3", 4: "preamp:4", 5: "preamp:1",
                                **{i: f"preamp:{i}" for i in range(6, 13)}, **daw}),
        D["com_rec"]: group(32, {**pre, 13: "afx:1", 14: "afx:2", 25: "afx:13", 26: "afx:14"}),
        D["monitor_a"]: group(2, {1: "afx:1", 2: "afx:2"}),
        D["monitor_b"]: group(2, {1: "mix1:L", 2: "mix1:R"}),
        D["headphone_1"]: group(2, {1: "mix1:L", 2: "mix1:R"}),
        D["headphone_2"]: group(2, {1: "mix1:L", 2: "mix1:R"}),
        D["line_out"]: group(16, {1: "spdif:L", 2: "spdif:R", 3: "afx:13", 4: "afx:14",
                                  5: "afx:13", 6: "afx:14"}),
        D["spdif_out"]: group(2, {1: "mix1:L", 2: "mix1:R"}),
        D["adat_out"]: group(16, {1: "compplay:1", 2: "compplay:2"}),
    }


def step(rec, plan):
    rec.update(R.apply(rec, plan))
    return R.view(rec)


def test_each_mix_shows_its_own_input():
    s = R.view(real())["strips"]
    assert [m["input"] for m in s[0]["mixes"]] == ["preamp:1", "preamp:4", "preamp:1", "preamp:9"]
    assert s[12]["mixes"][0] == {"input": "compplay:1", "fx": False, "afx": None, "name": "DAW 1"}
    assert s[12]["mixes"][1]["input"] == "mute"


def test_insert_on_daw_strip_reuses_the_afx_channel_already_fed_by_it():
    rec = real()
    plan = R.plan_strip_fx(rec, 13, True, mix=0)
    # AFX 13 already takes DAW 1, so only Mix 1's strip is re-pointed; nothing else moves
    assert plan == {D["mix_ch1"]: [(12, "afx:13")]}
    v = step(rec, plan)
    assert v["strips"][12]["mixes"][0] == {"input": "compplay:1", "fx": True, "afx": 13, "name": "DAW 1"}
    assert v["strips"][12]["mixes"][2]["input"] == S1            # Mix 3 untouched
    # line outs 3-6 still use AFX 13, so its input can't be swapped from the strip...
    with pytest.raises(routing.Refused, match="AFX 13 also feeds"):
        R.plan_strip_input(rec, 13, "compplay:5", mix=0)
    # ...and removing the inserts leaves that chain fed
    plan = R.plan_strip_fx(rec, 13, False, mix=0)
    assert plan == {D["mix_ch1"]: [(12, "compplay:1")]}


def test_insert_never_refeeds_the_master_chain():
    rec = real()
    # strip 1 is Preamp 1; AFX 1 is the Mix 1 -> Monitor A chain. AFX 5 already takes Preamp 1.
    assert R.plan_strip_fx(rec, 1, True, mix=0) == {
        D["mix_ch1"]: [(0, "afx:5")], D["mix_ch3"]: [(0, "afx:5")]}
    # strip 2 is Preamp 2: no AFX takes it, AFX 2 is busy, so a free channel is fed
    plan = R.plan_strip_fx(rec, 2, True, mix=0)
    k = plan[D["afx_in"]][0][0] + 1
    assert k >= 17 and plan[D["afx_in"]] == [(k - 1, "preamp:2")]
    assert plan[D["mix_ch1"]] == [(1, f"afx:{k}")] and plan[D["mix_ch3"]] == [(1, f"afx:{k}")]
    assert D["mix_ch2"] not in plan and D["mix_ch4"] not in plan
    v = step(rec, plan)
    assert v["strips"][1]["mixes"][0]["afx"] == k and v["outputs"][0]["pairs"][0]["source"] == "custom"
    # removing them frees the channel again
    v = step(rec, R.plan_strip_fx(rec, 2, False, mix=0))
    assert v["afx_inputs"][k - 1] == "mute" and v["strips"][1]["mixes"][2]["input"] == "preamp:2"


def test_input_change_only_touches_mixes_that_match():
    rec = real()
    plan = R.plan_strip_input(rec, 4, "adat:1", mix=0)        # Mix 1 and Mix 3 carry Preamp 4
    assert set(plan) == {D["mix_ch1"], D["mix_ch3"], D["com_rec"]}
    plan = R.plan_strip_input(rec, 1, "preamp:5", mix=1)      # Mix 2's strip 1 is on its own
    assert plan == {D["mix_ch2"]: [(0, "preamp:5")]}


def test_this_mix_only():
    rec = real()
    # Preamp 4 is on strip 4 in Mix 1 and Mix 3; change Mix 3 alone
    plan = R.plan_strip_input(rec, 4, "adat:1", mix=2, only=True)
    assert plan == {D["mix_ch3"]: [(3, "adat:1")]}
    v = step(rec, plan)
    assert [m["input"] for m in v["strips"][3]["mixes"]] == ["preamp:4", "mute", "adat:1", "preamp:12"]
    # inserts on one mix only: the other mix keeps its direct input
    plan = R.plan_strip_fx(rec, 2, True, mix=0, only=True)
    assert D["mix_ch1"] in plan and D["mix_ch3"] not in plan
