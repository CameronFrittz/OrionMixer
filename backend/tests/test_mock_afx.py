"""Simulated AFX rack follows the vendor chain rules and real API shape."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import mock_afx  # noqa: E402
from fastapi import FastAPI  # noqa: E402


def client():
    app = FastAPI()
    mock_afx.mount(app)
    return TestClient(app)


def chain(c, ch):
    return [(s["type"], s["instance"]) for s in c.get("/api/afx/memorycat-test").json()["channels"][str(ch)]]


def test_catalog_and_seed():
    c = client()
    st = c.get("/api/afx/memorycat-test").json()
    loadable = {e["id"] for e in st["effects"] if e["loadable"]}
    assert loadable == {"memory_brigade", "instinct", "deesser", "turboensembler", "bbdchorus"}
    assert len(st["effects"]) == 80 and chain(c, 0)[0] == (73, 0)


def test_load_move_remove_and_instance_budget():
    c = client()
    post = lambda **b: c.post("/api/afx/memorycat-test/chain", json=b)
    assert post(channel=10, operation="load", slot=0, effect_id="instinct").status_code == 200
    assert post(channel=11, operation="load", slot=3, effect_id="instinct").status_code == 200
    r = post(channel=12, operation="load", slot=0, effect_id="instinct")   # only 2 captured instances
    assert r.status_code == 400 and "instances" in r.json()["error"]
    assert post(channel=10, operation="load", slot=1, effect_id="memory_brigade").status_code == 200
    assert post(channel=10, operation="move", slot=0, source=1).status_code == 200
    assert [t for t, _ in chain(c, 10)[:2]] == [73, 75]
    assert post(channel=10, operation="remove", slot=0).status_code == 200
    assert chain(c, 10)[0][0] == 75 and chain(c, 10)[7] == (0, 0)
    # effects we can't load are preserved and locked
    assert post(channel=4, operation="remove", slot=0).status_code == 400


def test_linked_pair_edits_and_parameters():
    c = client()
    assert c.post("/api/afx/link", json={"pair": 3, "enabled": True}).status_code == 200
    assert c.post("/api/afx/memorycat-test/chain",
                  json={"channel": 6, "operation": "load", "slot": 0}).status_code == 200
    (t6, i6), (t7, i7) = chain(c, 6)[0], chain(c, 7)[0]
    assert t6 == t7 == 73 and i6 != i7
    vals = dict(blend=10, level=90, feedback=0, chrs_vibr=1, depth=5, delay=50, lpf_fc=100, size=1)
    r = c.post("/api/afx/memorycat-test/parameters", json={"channel": 6, "instance": i6, "values": vals})
    assert r.json()["mirrored"]
    params = c.get("/api/afx/memorycat-test").json()["parameters"]
    assert params[str(i6)] == params[str(i7)] == vals
    bad = c.post("/api/afx/memorycat-test/parameters",
                 json={"channel": 6, "instance": i6, "values": {**vals, "level": 101}})
    assert bad.status_code == 400
