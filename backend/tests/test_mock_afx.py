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


def test_effect_meters_follow_the_rack_order():
    """meters_raw: one [level, gain reduction] pair per loaded effect, AFX channel
    ascending then slot ascending, empty slots skipped; unused pairs are 96, 96."""
    rack, params = mock_afx.MockRack(), mock_afx.MockParams()
    category = {e["type_id"]: e["category"] for e in rack.choices}
    assert category[27] == "Dynamics" and category[73] != "Dynamics"
    # seed: Memory Cat on AFX 1, De-Esser on AFX 3, PowerGate on AFX 5; add one before the
    # De-Esser's channel and one behind it on the same channel, leaving a gap between the slots
    rack.change_chain(mock_afx.ChainChange(channel=1, operation="load", slot=0, effect_id="instinct"))
    rack.chains[2] = [(27, 0), (0, 0), (0, 0), (73, 1)] + [(0, 0)] * 4
    order = [(t, i) for c in range(32) for t, i in rack.chains[c] if t]
    assert order == [(73, 0), (75, 0), (27, 0), (73, 1), (39, 0)]
    deesser = order.index((27, 0))

    seen = []
    for half_second in range(40):
        m = mock_afx.meters_raw(rack, params, 1000 + half_second / 2)
        b = m["bytes"]
        assert m["base"] == 32 and len(b) == 32 and b[2 * len(order):] == [96] * (32 - 2 * len(order))
        for n, (t, _) in enumerate(order):
            assert 10 <= b[2 * n] <= 30
            assert 0 <= b[2 * n + 1] <= 40 and (category[t] == "Dynamics" or b[2 * n + 1] == 0)
        seen.append(b[2 * deesser + 1])
    assert max(seen) > 0 and len(set(seen)) > 3                      # the compressor's needle moves
    assert mock_afx.meters_raw(rack, params, 1000.01) == mock_afx.meters_raw(rack, params, 1000.4)   # 2 a second

    params.write_active(27, 0, False)                                 # bypassed: no gain reduction
    assert all(mock_afx.meters_raw(rack, params, 1000 + k / 2)["bytes"][2 * deesser + 1] == 0 for k in range(40))

    # only the first 16 effects fit
    rack.chains[20] = [(27, k) for k in range(1, 9)]
    rack.chains[21] = [(27, k) for k in range(9, 17)]
    full = mock_afx.meters_raw(rack, params, 1000)["bytes"]
    assert len(full) == 32 and 96 not in full[0::2]


def test_mock_snapshot_carries_effect_meters():
    from orion_backend import mock
    snap = TestClient(mock.app, base_url="http://127.0.0.1:8714").get("/api/state").json()
    raw = snap["meters_raw"]
    assert raw["base"] == 32 and len(raw["bytes"]) == 32
    loaded = sum(1 for chain in mock._rack.chains.values() for t, _ in chain if t)
    assert all(v < 96 for v in raw["bytes"][0:2 * min(loaded, 16):2])
    assert raw["bytes"][2 * min(loaded, 16):] == [96] * (32 - 2 * min(loaded, 16))
