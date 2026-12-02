"""Experimental effect loading: off by default, widens the loadable set when on."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import mock  # noqa: E402

C = TestClient(mock.app, base_url="http://127.0.0.1:8714")
FIVE = {"memory_brigade", "instinct", "deesser", "turboensembler", "bbdchorus"}


def post(path, **body):
    return C.post(path, json=body)


def effects():
    return C.get("/api/afx/memorycat-test").json()["effects"]


def chain(ch):
    return [(s["type"], s["instance"]) for s in C.get("/api/afx/memorycat-test").json()["channels"][str(ch)]]


def test_off_by_default_only_the_captured_five_load():
    assert C.get("/api/orion/effects").json()["experimental"] is False
    assert {e["id"] for e in effects() if e["loadable"]} == FIVE
    r = post("/api/afx/memorycat-test/chain", channel=20, operation="load", slot=0, effect_id="uad_1176")
    assert r.status_code == 400


def test_switch_on_loads_named_catalog_effects_and_owner_named_types():
    try:
        st = post("/api/orion/effects/experimental", enabled=True).json()
        assert st["experimental"] and st["catalog_types"] == 38
        loadable = {e["id"]: e for e in effects() if e["loadable"]}
        assert FIVE < set(loadable) and len(loadable) == 38 and loadable["uad_1176"]["type_id"] == 9

        # two compressors on one channel, a third on another: distinct copies of the effect
        for ch, slot in [(20, 0), (20, 1), (21, 0)]:
            assert post("/api/afx/memorycat-test/chain", channel=ch, operation="load", slot=slot,
                        effect_id="uad_1176").status_code == 200
        assert chain(20)[:2] == [(9, 0), (9, 1)] and chain(21)[0] == (9, 2)
        assert post("/api/afx/memorycat-test/chain", channel=20, operation="move", slot=0, source=1).status_code == 200
        assert chain(20)[:2] == [(9, 1), (9, 0)]
        for _ in range(2):
            assert post("/api/afx/memorycat-test/chain", channel=20, operation="remove", slot=0).status_code == 200
        post("/api/afx/memorycat-test/chain", channel=21, operation="remove", slot=0)
        assert chain(20)[0] == (0, 0)

        # an effect type the catalog can't name: the owner names it, then it loads too.
        # The mock rack has type 39 (PowerGate, in the catalog) on AFX 5; 41 is unknown.
        st = post("/api/orion/effects/name", type_id=41, name="  My Opto Comp ").json()
        assert st["extra"] == [{"id": "type_41", "name": "My Opto Comp", "category": "Your effects",
                                "type_id": 41, "loadable": True}]
        assert post("/api/afx/memorycat-test/chain", channel=22, operation="load", slot=0,
                    effect_id="type_41").status_code == 200
        assert chain(22)[0] == (41, 0)
        post("/api/afx/memorycat-test/chain", channel=22, operation="remove", slot=0)
        assert post("/api/orion/effects/name", type_id=300, name="x").status_code == 400
        assert post("/api/orion/effects/name", type_id=41, name="").json()["extra"] == []
    finally:
        post("/api/orion/effects/experimental", enabled=False)
    assert {e["id"] for e in effects() if e["loadable"]} == FIVE
