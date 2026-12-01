"""Input-control safety rules (inputs.py) against the real Orion profile, plus the
mock's HTTP endpoints. No device needed."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import inputs, vendor_root  # noqa: E402
from orion_backend.inputs import Refused, plan_digital_gain, plan_link, plan_preamp  # noqa: E402

RULES = inputs.load_rules(vendor_root() / "profiles" / "orion_studio_sc.json")
MIC, LINE, HIZ = (RULES.mode_values[m] for m in ("mic", "line", "hiz"))
UNLINKED = {"preamp": [False] * 6, "adat": [False] * 8, "spdif": [False]}


def chans(**over):
    out = [{"ch": c, "mode": "mic", "gain": 30, "phantom": False, "phase_invert": False}
           for c in range(12)]
    for key, patch in over.items():
        out[int(key[1:])].update(patch)
    return out


def linked(bank="preamp", pair=0):
    links = {k: list(v) for k, v in UNLINKED.items()}
    links[bank][pair] = True
    return links


def test_profile_limits():
    assert RULES.n_preamp == 12 and RULES.n_adat == 16 and RULES.n_spdif == 2
    assert RULES.hiz_channels == (0, 1, 2, 3)
    assert RULES.mode_gain["mic"] == (0, 75) and RULES.mode_gain["line"] == (-6, 20)
    assert RULES.pairs == {"preamp": 6, "adat": 8, "spdif": 1}


@pytest.mark.parametrize("ch", [-1, 12, 99])
def test_out_of_range_channels_are_refused(ch):
    with pytest.raises(Refused):
        plan_preamp(RULES, chans(), UNLINKED, ch, gain=10)
    with pytest.raises(Refused):
        plan_digital_gain(RULES, UNLINKED, "adat", ch + 4 if ch > 0 else ch, 0)


def test_gain_must_fit_current_mode():
    assert plan_preamp(RULES, chans(), UNLINKED, 3, gain=75) == [("param", "gain", 3, 75)]
    with pytest.raises(Refused, match="line"):
        plan_preamp(RULES, chans(c3={"mode": "line"}), UNLINKED, 3, gain=40)


def test_phantom_only_in_mic_mode():
    assert plan_preamp(RULES, chans(), UNLINKED, 0, phantom=True) == [("param", "phantom", 0, 1)]
    with pytest.raises(Refused, match="mic"):
        plan_preamp(RULES, chans(c0={"mode": "line"}), UNLINKED, 0, phantom=True)


def test_leaving_mic_turns_phantom_off_first_and_fits_gain():
    ops = plan_preamp(RULES, chans(c2={"phantom": True, "gain": 60}), UNLINKED, 2, mode="line")
    assert ops == [("param", "phantom", 2, 0), ("param", "input_mode", 2, LINE),
                   ("param", "gain", 2, 20)]


def test_hiz_only_on_first_four():
    assert ("param", "input_mode", 3, HIZ) in plan_preamp(RULES, chans(), UNLINKED, 3, mode="hiz")
    with pytest.raises(Refused, match="Hi-Z"):
        plan_preamp(RULES, chans(), UNLINKED, 4, mode="hiz")


def test_linked_pair_mirrors_gain_phantom_phase():
    ops = plan_preamp(RULES, chans(), linked(), 1, gain=44, phantom=True, phase_invert=True)
    assert ops == [("param", "gain", 1, 44), ("param", "gain", 0, 44),
                   ("param", "phantom", 1, 1), ("param", "phantom", 0, 1),
                   ("param", "phase_invert", 1, 1), ("param", "phase_invert", 0, 1)]


def test_linked_mode_change_unlinks_sets_both_relinks():
    ops = plan_preamp(RULES, chans(c0={"phantom": True}, c1={"phantom": True}),
                      linked(), 0, mode="line")
    assert ops[0] == ("link", "preamp", 0, False) and ops[-1] == ("link", "preamp", 0, True)
    assert ("param", "input_mode", 0, LINE) in ops and ("param", "input_mode", 1, LINE) in ops
    for c in (0, 1):  # phantom off before each channel's mode change
        assert ops.index(("param", "phantom", c, 0)) < ops.index(("param", "input_mode", c, LINE))


def test_link_on_syncs_upper_channel_to_lower():
    cur = chans(c4={"gain": 50, "phantom": True, "phase_invert": True},
                c5={"mode": "line", "gain": 5})
    ops = plan_link(RULES, cur, {}, "preamp", 2, True)
    assert ops[0] == ("param", "input_mode", 5, MIC)       # mode before the link engages
    assert ops[1] == ("link", "preamp", 2, True)
    assert ops[2:] == [("param", "gain", 5, 50), ("param", "phantom", 5, 1),
                       ("param", "phase_invert", 5, 1)]
    assert plan_link(RULES, cur, {}, "preamp", 2, False) == [("link", "preamp", 2, False)]
    with pytest.raises(Refused):
        plan_link(RULES, cur, {}, "preamp", 6, True)


def test_digital_gain_range_and_link():
    with pytest.raises(Refused):
        plan_digital_gain(RULES, UNLINKED, "spdif", 0, 13)
    assert plan_digital_gain(RULES, linked("spdif"), "spdif", 1, -6) == [
        ("param", "spdif_gain", 1, -6), ("param", "spdif_gain", 0, -6)]
    rows = {"adat": [{"ch": c, "gain": 3 if c == 6 else 0} for c in range(16)]}
    assert plan_link(RULES, [], rows, "adat", 3, True) == [
        ("link", "adat", 3, True), ("param", "adat_gain", 7, 3)]


def test_mock_endpoints():
    from orion_backend import mock
    c = TestClient(mock.app, base_url="http://127.0.0.1:8714")
    info = c.get("/api/orion/inputs").json()
    assert info["preamps"] == 12 and info["links"]["preamp"] == [False] * 6
    assert c.post("/api/orion/link", json={"bank": "preamp", "pair": 5, "enabled": True}).status_code == 200
    assert c.post("/api/orion/preamp", json={"channel": 10, "gain": 61, "phase_invert": True}).status_code == 200
    ch = {x["ch"]: x for x in c.get("/api/state").json()["channels"]}
    assert ch[10]["gain"] == ch[11]["gain"] == 61 and ch[11]["phase_invert"]
    r = c.post("/api/orion/preamp", json={"channel": 7, "mode": "hiz"})
    assert r.status_code == 400 and "Hi-Z" in r.json()["detail"]
    assert c.post("/api/orion/digital-gain", json={"bank": "adat", "channel": 15, "gain": 12}).status_code == 200
    assert c.get("/api/state").json()["adat"][15]["gain"] == 12
