"""Experimental effect settings: layouts from the vendor catalog, and reading /
changing one control through the simulated rack."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import afx_params, mock  # noqa: E402

C = TestClient(mock.app, base_url="http://127.0.0.1:8714")
PARAMS = "/api/orion/effect-params"


def post(path, **body):
    return C.post(path, json=body)


def get(channel, slot):
    return C.get(PARAMS, params={"channel": channel, "slot": slot})


def load(channel, slot, effect_id):
    r = post("/api/afx/memorycat-test/chain", channel=channel, operation="load", slot=slot, effect_id=effect_id)
    assert r.status_code == 200, r.text
    return r.json()["channels"][str(channel)][slot]["instance"]


def remove(channel, slot=0):
    post("/api/afx/memorycat-test/chain", channel=channel, operation="remove", slot=slot)


@pytest.fixture
def experimental():
    post("/api/orion/effects/experimental", enabled=True)
    try:
        yield
    finally:
        post("/api/orion/effects/experimental", enabled=False)
        afx_params.writes_disabled = None


def values(state):
    return {c["id"]: c["value"] for c in state["controls"]}


def test_layouts_come_from_the_catalog():
    layouts = afx_params.layouts()
    assert afx_params.MEMORY_CAT not in layouts and 1 not in layouts      # own editor; ClearQ is banded
    assert 75 not in layouts                                              # Instinct: 104-byte block
    for layout in layouts.values():
        assert 1 <= layout["n"] <= 64 and layout["controls"]
        used = [b for c in layout["controls"] for b in range(c["offset"], c["offset"] + c["width"])]
        assert len(used) == len(set(used)) and max(used) < layout["n"]
        for c in layout["controls"]:
            assert c["width"] in (1, 2) and c["min"] < c["max"]
            assert (c["kind"] == "enum") == bool(c["options"])

    tube = layouts[41]      # Tubechild 670: known only from Antelope's other interfaces
    assert (tube["n"], tube["source"]) == (4, "sibling")
    assert [(c["id"], c["offset"], c["min"], c["max"]) for c in tube["controls"]] == [
        ("input_gain", 0, 0, 100), ("threshold", 1, 0, 100), ("time_constant", 2, 0, 5), ("output_gain", 3, 0, 100)]

    fet = layouts[9]        # FET-A76: captured on an Orion (frame offsets 20..24)
    assert (fet["n"], fet["source"]) == (5, "orion")
    assert [(c["id"], c["offset"], c["kind"]) for c in fet["controls"]] == [
        ("input", 0, "continuous"), ("output", 1, "continuous"), ("attack", 2, "continuous"),
        ("release", 3, "continuous"), ("ratio", 4, "enum")]
    assert (fet["controls"][0]["min"], fet["controls"][0]["max"]) == (0, 60)
    assert fet["controls"][4]["options"] == {"1": "4", "2": "8", "4": "12", "8": "20"}

    gate = {c["id"]: c for c in layouts[39]["controls"]}      # PowerGate: two-byte and signed fields
    assert layouts[39]["n"] == 9
    assert (gate["attack"]["offset"], gate["attack"]["width"], gate["attack"]["max"]) == (2, 2, 750)
    assert (gate["gain"]["signed"], gate["gain"]["min"], gate["gain"]["max"]) == (True, -24, 12)


def test_refused_while_the_switch_is_off():
    assert C.get("/api/orion/effects").json()["experimental"] is False
    before = len(mock._params.writes)
    assert get(4, 0).status_code == 400
    r = post(PARAMS, channel=4, slot=0, control="threshold", value=10)
    assert r.status_code == 400 and "experimental" in r.json()["detail"]
    assert len(mock._params.writes) == before


def test_read_and_change_one_control(experimental):
    inst = load(23, 0, "tubechild670")
    try:
        st = get(23, 0).json()
        assert (st["type_id"], st["instance"], st["name"], st["source"]) == (41, inst, "Tubechild 670", "sibling")
        assert st["active"] is True and st["block"] == "2837023c"
        assert values(st) == {"input_gain": 40, "threshold": 55, "time_constant": 2, "output_gain": 60}

        before = len(mock._params.writes)
        r = post(PARAMS, channel=23, slot=0, control="threshold", value=70)
        assert r.status_code == 200
        assert values(r.json()) == {"input_gain": 40, "threshold": 70, "time_constant": 2, "output_gain": 60}
        # the whole block is written once, with only that byte changed
        assert mock._params.writes[before:] == [(41, inst, bytes([40, 70, 2, 60]))]
        assert get(23, 0).json()["block"] == "28460" + "23c"

        # out of range, unknown control, not a whole number: refused, nothing sent
        for control, value in [("threshold", 101), ("threshold", -1), ("time_constant", 6), ("nope", 1)]:
            r = post(PARAMS, channel=23, slot=0, control=control, value=value)
            assert r.status_code == 400, (control, value)
        assert post(PARAMS, channel=23, slot=0, control="threshold", value=1.5).status_code == 422
        assert "between 0 and 100" in post(PARAMS, channel=23, slot=0, control="threshold", value=101).json()["detail"]
        assert len(mock._params.writes) == before + 1 and get(23, 0).json()["block"] == "28460" + "23c"
    finally:
        remove(23)


def test_enum_two_byte_and_signed_controls(experimental):
    load(22, 0, "uad_1176")
    try:
        assert post(PARAMS, channel=22, slot=0, control="ratio", value=4).json()["block"] == "0000000004"
        assert post(PARAMS, channel=22, slot=0, control="ratio", value=3).status_code == 400    # not a button
        assert post(PARAMS, channel=22, slot=0, control="input", value=61).status_code == 400
    finally:
        remove(22)
    # the mock rack has a PowerGate (type 39) on AFX 5
    st = post(PARAMS, channel=4, slot=0, control="attack", value=750).json()
    assert st["source"] == "orion" and st["block"] == "0000ee020000000000"
    st = post(PARAMS, channel=4, slot=0, control="gain", value=-24).json()
    assert st["block"] == "0000ee0200000000e8" and values(st)["gain"] == -24 and values(st)["attack"] == 750
    assert post(PARAMS, channel=4, slot=0, control="gain", value=13).status_code == 400
    assert post(PARAMS, channel=4, slot=0, control="hold", value=5001).status_code == 400


def test_empty_slot_memory_cat_and_undecoded_effects_refused(experimental):
    assert get(4, 1).status_code == 400 and "empty" in get(4, 1).json()["detail"]
    r = get(0, 0)                                               # Memory Cat on AFX 1
    assert r.status_code == 400 and "Memory Cat" in r.json()["detail"]
    assert post(PARAMS, channel=0, slot=0, control="blend", value=10).status_code == 400
    assert get(32, 0).status_code == 400 and get(0, 8).status_code == 400
    load(21, 0, "guitar_cab")                                   # no parameter block recorded anywhere
    try:
        assert get(21, 0).status_code == 400
    finally:
        remove(21)


def test_linked_pair_gets_the_same_block(experimental):
    post("/api/afx/link", pair=10, enabled=True)
    try:
        load(20, 0, "tubechild670")                             # a linked load puts one on each side
        chains = C.get("/api/afx/memorycat-test").json()["channels"]
        left, right = chains["20"][0]["instance"], chains["21"][0]["instance"]
        assert left != right and chains["21"][0]["type"] == 41
        before = len(mock._params.writes)
        r = post(PARAMS, channel=20, slot=0, control="output_gain", value=33)
        assert r.status_code == 200 and r.json()["mirrored"] is True
        sent = mock._params.writes[before:]
        assert [(t, i) for t, i, _ in sent] == [(41, right), (41, left)]        # partner first
        assert sent[0][2] == sent[1][2] and sent[0][2][3] == 33
        assert get(21, 0).json()["block"] == get(20, 0).json()["block"]

        post("/api/afx/link", pair=10, enabled=False)           # unlinked: only this side
        before = len(mock._params.writes)
        assert post(PARAMS, channel=20, slot=0, control="output_gain", value=34).json()["mirrored"] is False
        assert [(t, i) for t, i, _ in mock._params.writes[before:]] == [(41, left)]
    finally:
        post("/api/afx/link", pair=10, enabled=False)
        remove(20)
        remove(21)


def test_bad_readback_switches_writes_off(experimental):
    class Stuck:                    # a device that ignores the write
        def __init__(self):
            self.writes = 0

        def read(self, type_id, instance, n):
            return {"active": True, "block": bytes(n)}

        def write(self, type_id, instance, block):
            self.writes += 1

    rack = {"channels": {"0": [{"type": 41, "instance": 0}] + [{"type": 0, "instance": 0}] * 7}, "links": [None] * 16}
    stuck = Stuck()
    service = afx_params.Params(lambda: rack, stuck)
    with pytest.raises(RuntimeError, match="didn't read back"):
        service.set(0, 0, "threshold", 5)
    with pytest.raises(RuntimeError, match="restart"):
        service.set(0, 0, "threshold", 6)
    assert stuck.writes == 1
    # the HTTP layer reports it as a conflict, and reading still works
    load(23, 0, "tubechild670")
    try:
        r = post(PARAMS, channel=23, slot=0, control="threshold", value=5)
        assert r.status_code == 409 and "restart" in r.json()["detail"]
        assert get(23, 0).status_code == 200
    finally:
        remove(23)


def test_short_block_is_an_error_not_a_write():
    class Short:
        def read(self, type_id, instance, n):
            return {"active": None, "block": b"\x01"}

        def write(self, type_id, instance, block):
            raise AssertionError("nothing may be written")

    rack = {"channels": {"0": [{"type": 41, "instance": 0}]}, "links": []}
    post("/api/orion/effects/experimental", enabled=True)
    try:
        with pytest.raises(RuntimeError, match="unexpected size"):
            afx_params.Params(lambda: rack, Short()).set(0, 0, "threshold", 5)
    finally:
        post("/api/orion/effects/experimental", enabled=False)
