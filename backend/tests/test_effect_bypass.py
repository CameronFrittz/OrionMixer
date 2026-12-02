"""Experimental effect bypass through the simulated rack: refused while the
switch is off, a verified round trip, linked mirroring, a whole channel, an
effect without decoded settings, and the lockout after a bad readback."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import afx_bypass, mock  # noqa: E402

C = TestClient(mock.app, base_url="http://127.0.0.1:8714")
BYPASS = "/api/orion/effect-bypass"
CHANNEL = "/api/orion/effect-bypass-channel"


def post(path, **body):
    return C.post(path, json=body)


def get(channel, slot):
    return C.get(BYPASS, params={"channel": channel, "slot": slot})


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
        afx_bypass.writes_disabled = None


def test_refused_while_the_switch_is_off():
    post("/api/orion/effects/experimental", enabled=False)
    before = len(mock._params.bypass_writes)
    r = post(BYPASS, channel=2, slot=0, active=False)
    assert r.status_code == 400 and "experimental" in r.json()["detail"]
    assert get(2, 0).status_code == 400
    assert post(CHANNEL, channel=2, active=False).status_code == 400
    assert len(mock._params.bypass_writes) == before


def test_round_trip_and_refusals(experimental):
    r = get(2, 0)                                   # Master De-Esser on AFX 3
    assert r.status_code == 200 and r.json()["active"] is True and r.json()["type_id"] == 27
    r = post(BYPASS, channel=2, slot=0, active=False)
    assert r.status_code == 200, r.text
    assert r.json()["active"] is False and r.json()["mirrored"] is False
    assert get(2, 0).json()["active"] is False
    assert mock._params.bypass_writes[-1] == (27, 0, False)
    assert post(BYPASS, channel=2, slot=0, active=True).json()["active"] is True
    assert get(2, 0).json()["active"] is True

    assert get(2, 1).status_code == 400 and "empty" in get(2, 1).json()["detail"]
    assert get(32, 0).status_code == 400 and get(0, 8).status_code == 400
    assert post(BYPASS, channel=2, slot=0, active=1).status_code == 422      # not a boolean


def test_memory_cat_and_effects_without_settings(experimental):
    r = post(BYPASS, channel=0, slot=0, active=False)            # Memory Cat on AFX 1
    assert r.status_code == 200 and r.json()["name"] == "Memory Cat"
    assert post(BYPASS, channel=0, slot=0, active=True).json()["active"] is True
    load(21, 0, "guitar_cab")                                   # no parameter block decoded anywhere
    try:
        assert C.get("/api/orion/effect-params", params={"channel": 21, "slot": 0}).status_code == 400
        assert get(21, 0).json()["active"] is True
        assert post(BYPASS, channel=21, slot=0, active=False).json()["active"] is False
    finally:
        remove(21)
    inst = load(21, 0, "guitar_cab")                            # a copy loaded again comes back active
    try:
        assert get(21, 0).json()["instance"] == inst and get(21, 0).json()["active"] is True
    finally:
        remove(21)


def test_linked_pair_is_mirrored_partner_first(experimental):
    post("/api/afx/link", pair=10, enabled=True)
    try:
        load(20, 0, "tubechild670")
        chains = C.get("/api/afx/memorycat-test").json()["channels"]
        left, right = chains["20"][0]["instance"], chains["21"][0]["instance"]
        before = len(mock._params.bypass_writes)
        r = post(BYPASS, channel=20, slot=0, active=False)
        assert r.status_code == 200 and r.json()["mirrored"] is True and r.json()["partner_channel"] == 21
        assert mock._params.bypass_writes[before:] == [(41, right, False), (41, left, False)]
        assert get(21, 0).json()["active"] is False

        post("/api/afx/link", pair=10, enabled=False)           # unlinked: only this side
        before = len(mock._params.bypass_writes)
        assert post(BYPASS, channel=20, slot=0, active=True).json()["mirrored"] is False
        assert mock._params.bypass_writes[before:] == [(41, left, True)]
        assert get(21, 0).json()["active"] is False
    finally:
        post("/api/afx/link", pair=10, enabled=False)
        remove(20)
        remove(21)


def test_whole_channel(experimental):
    load(24, 0, "tubechild670")
    load(24, 1, "guitar_cab")
    try:
        r = post(CHANNEL, channel=24, active=False)
        assert r.status_code == 200, r.text
        assert [e["slot"] for e in r.json()["effects"]] == [0, 1]
        assert get(24, 0).json()["active"] is False and get(24, 1).json()["active"] is False
        assert post(CHANNEL, channel=24, active=True).status_code == 200
        assert get(24, 0).json()["active"] is True and get(24, 1).json()["active"] is True
        r = post(CHANNEL, channel=25, active=False)             # nothing loaded there
        assert r.status_code == 400
    finally:
        remove(24, 1)
        remove(24, 0)


class Liar:
    """A device that accepts the write and keeps reporting the old state."""

    def __init__(self):
        self.writes = []

    def read_active(self, type_id, instance):
        return True

    def write_active(self, type_id, instance, active):
        self.writes.append((type_id, instance, active))


def rack(*chains):
    return {"channels": {str(c): chain + [{"type": 0, "instance": 0}] * (8 - len(chain))
                         for c, chain in enumerate(chains)}, "links": [False] * 16}


def test_mismatch_switches_bypass_off_until_restart(experimental):
    liar = Liar()
    service = afx_bypass.Bypass(lambda: rack([{"type": 41, "instance": 0}]), liar)
    with pytest.raises(RuntimeError, match="didn't read back"):
        service.set(0, 0, False)
    with pytest.raises(RuntimeError, match="restart"):
        service.set(0, 0, False)
    assert liar.writes == [(41, 0, False)]
    assert service.get(0, 0)["active"] is True                  # reading still works
    # the HTTP layer reports the lockout as a conflict and sends nothing
    before = len(mock._params.bypass_writes)
    r = post(BYPASS, channel=2, slot=0, active=False)
    assert r.status_code == 409 and "restart" in r.json()["detail"]
    assert len(mock._params.bypass_writes) == before


def test_channel_stops_at_the_first_failure(experimental):
    class FailsSecond(Liar):
        def read_active(self, type_id, instance):
            if type_id == 27:
                raise RuntimeError("The Orion didn't answer")
            return dict(self.state).get((type_id, instance), True)

        def __init__(self):
            super().__init__()
            self.state = {}

        def write_active(self, type_id, instance, active):
            super().write_active(type_id, instance, active)
            self.state[(type_id, instance)] = active

    dev = FailsSecond()
    chain = [{"type": 41, "instance": 0}, {"type": 27, "instance": 0}, {"type": 9, "instance": 0}]
    service = afx_bypass.Bypass(lambda: rack(chain), dev)
    with pytest.raises(RuntimeError, match="1 of 3 .* slot 2"):
        service.set_channel(0, False)
    assert dev.writes == [(41, 0, False)]                       # nothing after the failure
    assert afx_bypass.writes_disabled is None                   # a failed read is not a bad readback


def test_real_driver_frames():
    """The real driver's frames, against a fake device worker (no hardware)."""
    from types import SimpleNamespace

    from orion_backend.real import _RealParams

    class Transport:
        def __init__(self, reply_state):
            self.sent, self.reply_state = [], reply_state

        def write(self, payload):
            self.sent.append(bytes(payload))

        def query(self, request, match, timeout, retries):
            self.sent.append(bytes(request))
            reply = bytearray(320)
            reply[:12] = _RealParams.REPLY_PREFIX
            reply[12:16] = request[12:16]
            reply[16] = self.reply_state
            return bytes(reply) if match(bytes(reply)) else None

    t = Transport(0)
    dev = SimpleNamespace(submit=lambda job, on_discard=None: job(t))
    driver = _RealParams(SimpleNamespace(DEV=dev, AFX_TEST=SimpleNamespace(parameter_query_failed_transport=None)))
    assert driver.read_active(73, 1) is False
    q = t.sent[-1]
    assert (q[0], q[4], q[8], q[12:16], q[16:20]) == (0x74, 0x11, 0x07, bytes([73, 0, 0, 0x80]), bytes([1, 0, 0, 0]))
    driver.write_active(27, 3, False)
    w = t.sent[-1]
    assert len(w) == 320 and (w[0], w[4], w[16], w[17], w[18], w[19]) == (0x70, 0x14, 0x98, 3, 27, 0)
    assert not any(w[1:4]) and not any(w[5:16]) and not any(w[20:])
    driver.write_active(27, 3, True)
    assert t.sent[-1][19] == 1
    with pytest.raises(RuntimeError, match="outside"):
        driver.read_active(73, 3)               # Memory Cat copies 3+ have no captured state query
    with pytest.raises(RuntimeError, match="outside"):
        driver.write_active(0, 0, True)
