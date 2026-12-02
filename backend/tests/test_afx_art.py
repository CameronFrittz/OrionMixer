"""Effect faceplates: layout files are checked against afx_params, and Antelope's
pictures are only ever served from inside their own folder. None of this needs
Antelope's software: the art folder is a temporary one made here."""
import copy
import json
import struct
import sys
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import afx_art, afx_params, mock  # noqa: E402

C = TestClient(mock.app, base_url="http://127.0.0.1:8714")
SHIPPED = {"tubechild670": 41, "lang": 14, "veq_432c": 66, "guitar_amp": 3}


def tiny_png() -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\x00")) + chunk(b"IEND", b""))


@pytest.fixture
def art(tmp_path, monkeypatch):
    """An empty stand-in for Antelope's afx image folder."""
    root = tmp_path / "afx"
    root.mkdir()
    (tmp_path / "secret.png").write_bytes(tiny_png())
    monkeypatch.setenv("ORION_AFX_ART", str(root))
    return root


def put(root: Path, rel: str, data: bytes | None = None):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(tiny_png() if data is None else data)


def test_shipped_layouts_are_valid():
    panels = afx_art.panels()
    assert {eid: p["type_id"] for eid, p in panels.items() if eid in SHIPPED} == SHIPPED
    files = sorted(p.stem for p in afx_art.panels_dir().glob("*.json"))
    assert files == sorted(panels), "a layout file in panels/ failed validation"
    for eid, panel in panels.items():
        params = {c["id"] for c in afx_params.layouts()[panel["type_id"]]["controls"]}
        layout = panel["layout"]
        faces = [layout] + (layout.get("variants") or {}).get("faces", [])
        for face in faces:
            assert {c["control"] for c in face["controls"]} <= params
        assert layout["notes"], f"{eid}: say what is uncertain"
        assert all(not i.startswith("/") and ".." not in i and i.endswith(".png") for i in panel["images"])
    amp = panels["guitar_amp"]["layout"]["variants"]
    assert amp["control"] == "model" and [f["value"] for f in amp["faces"]] == list(range(11))


def test_layout_validation():
    good = copy.deepcopy(afx_art.panels()["tubechild670"]["layout"])
    assert afx_art.validate(good, "tubechild670")[0] == 41

    def bad(change, effect_id="tubechild670"):
        layout = copy.deepcopy(good)
        change(layout)
        with pytest.raises(afx_art.Invalid):
            afx_art.validate(layout, effect_id)

    bad(lambda l: l["controls"][0].update(control="no_such_setting"))
    bad(lambda l: l.update(background="../../secret.png"))
    bad(lambda l: l.update(background="C:/Windows/x.png"))
    bad(lambda l: l.update(background="Tubechild670/default/background.jpg"))
    bad(lambda l: l["controls"][0].update(image="/etc/x.png"))
    bad(lambda l: l["controls"][0].update(image="a\\..\\b.png"))
    bad(lambda l: l["controls"][0].update(frames=0))
    bad(lambda l: l["controls"][0].update(frame_w=-4))
    bad(lambda l: l["controls"][0].update(x="12"))
    bad(lambda l: l["controls"][0].update(kind="wheel"))
    bad(lambda l: l["controls"][0].update(pointer="A/b.png"))            # two ways of drawing it
    bad(lambda l: l["controls"][2].update(values=[0, 1, 99]))            # time_constant is 0..5
    bad(lambda l: l["controls"].append(dict(l["controls"][0])))          # the same setting twice
    bad(lambda l: l["static"].append({"image": "A/b.png", "x": 1}))
    bad(lambda l: l.update(width=0))
    bad(lambda l: l.update(surprise=1))
    bad(lambda l: l.update(variants={"control": "nope", "faces": []}))
    bad(lambda l: None, effect_id="lang")                                # file name and effect disagree
    bad(lambda l: l.update(effect="memory_brigade"), effect_id="memory_brigade")   # no afx_params layout


def test_bypass_toggles_and_meters():
    panels = afx_art.panels()
    toggles = 0
    for eid, panel in panels.items():
        layout = panel["layout"]
        for face in [layout] + (layout.get("variants") or {}).get("faces", []):
            for s in face.get("static", []):
                if "bypassed" in s and "VuMeter/" not in s["image"]:
                    assert s.get("toggle") == "bypass", f"{eid}: {s['image']} follows bypass but can't be clicked"
                    toggles += 1
                assert "toggle" not in s or "bypassed" in s
    assert toggles >= 50
    with_meters = {eid for eid, p in panels.items() if p["layout"].get("meters")}
    assert {"uad_1176", "tubechild670", "opto2a", "ssl4kbus"} <= with_meters
    for eid in with_meters:
        for m in panels[eid]["layout"]["meters"]:
            assert m["image"] in panels[eid]["images"] and m["clip"]["image"] in panels[eid]["images"]
    opto = panels["opto2a"]["layout"]["meters"][0]
    assert opto["source_control"] == {"control": "meter", "output": [1]}
    assert panels["ssl4kbus"]["layout"]["meters"][0]["source"] == "gain_reduction"

    good = copy.deepcopy(panels["tubechild670"]["layout"])

    def bad(change):
        layout = copy.deepcopy(good)
        change(layout)
        with pytest.raises(afx_art.Invalid):
            afx_art.validate(layout, "tubechild670")

    needle = lambda l: l["meters"][0]                                     # noqa: E731
    afx_art.validate(good, "tubechild670")
    bad(lambda l: l["static"][0].update(toggle="bypass"))                 # the meter picture has no bypassed picture
    bad(lambda l: l["static"][1].update(toggle="power"))
    bad(lambda l: needle(l).update(kind="bar"))
    bad(lambda l: needle(l).update(source="input"))
    bad(lambda l: needle(l).update(image="../x.png"))
    bad(lambda l: needle(l).update(frame_w=0))
    bad(lambda l: needle(l).update(rest="12"))
    bad(lambda l: needle(l).pop("marks"))                                 # an output needle needs its scale
    bad(lambda l: needle(l).update(marks=[[0, 10]]))
    bad(lambda l: needle(l).update(marks=[[3, 40], [0, 20]]))              # readings must rise
    bad(lambda l: needle(l).update(marks=[[0, 20], [3, 20]]))
    bad(lambda l: needle(l).update(source_control={"control": "nope", "output": [1]}))
    bad(lambda l: needle(l).update(source_control={"control": "time_constant", "output": [9]}))
    bad(lambda l: needle(l).update(clip={"image": "A/b.png", "x": 1}))
    bad(lambda l: needle(l).update(gain_reduction=True))
    bad(lambda l: l.update(meters={}))
    gr = copy.deepcopy(good)
    gr["meters"][0].update(source="gain_reduction")
    gr["meters"][0].pop("marks")
    afx_art.validate(gr, "tubechild670")                                  # a resting GR needle needs no scale


def test_a_bad_layout_file_is_not_served(tmp_path, monkeypatch):
    good = afx_art.panels()["lang"]["layout"]
    (tmp_path / "lang.json").write_text(json.dumps(good), encoding="utf-8")
    broken = copy.deepcopy(afx_art.panels()["tubechild670"]["layout"])
    broken["controls"][0]["control"] = "no_such_setting"
    (tmp_path / "tubechild670.json").write_text(json.dumps(broken), encoding="utf-8")
    (tmp_path / "veq_432c.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(afx_art, "panels_dir", lambda: tmp_path)
    monkeypatch.setattr(afx_art, "_panels", None)
    assert list(afx_art.panels()) == ["lang"]
    assert C.get("/api/orion/afx-panel", params={"effect": "tubechild670"}).status_code == 404
    assert C.get("/api/orion/afx-panel", params={"effect": "lang"}).status_code == 200
    monkeypatch.setattr(afx_art, "_panels", None)     # the next test reads the real folder again


def test_without_the_artwork_panels_are_unavailable(art):
    listing = C.get("/api/orion/afx-panels")
    assert listing.status_code == 200
    body = listing.json()
    assert body["art"] is True                       # the (empty) folder exists
    assert {p["effect"]: p["type_id"] for p in body["panels"]}.items() >= SHIPPED.items()
    assert not any(p["available"] for p in body["panels"])
    assert all(isinstance(p["background"], str) and p["background"].endswith(".png") for p in body["panels"])
    assert set(SHIPPED.values()) <= set(body["params"]) and 73 not in body["params"]   # Memory Cat has its own editor
    for effect, type_id in SHIPPED.items():
        for params in ({"effect": effect}, {"type": type_id}):
            r = C.get("/api/orion/afx-panel", params=params)
            assert r.status_code == 200, r.text
            panel = r.json()
            assert (panel["effect"], panel["type_id"], panel["available"]) == (effect, type_id, False)
            assert panel["background"] in panel["missing"] and panel["hidpi"] == []
    assert C.get("/api/orion/afx-panel", params={"effect": "nope"}).status_code == 404
    assert C.get("/api/orion/afx-panel", params={"type": 73}).status_code == 404
    assert C.get("/api/orion/afx-panel").status_code == 404
    assert C.get("/api/orion/afx-art/Tubechild670/default/background.png").status_code == 404


def test_no_art_folder_at_all(tmp_path, monkeypatch):
    monkeypatch.setenv("ORION_AFX_ART", str(tmp_path / "missing"))
    assert afx_art.art_root() is None
    body = C.get("/api/orion/afx-panels").json()
    assert body["art"] is False and not any(p["available"] for p in body["panels"])
    assert C.get("/api/orion/afx-panel", params={"effect": "lang"}).json()["available"] is False
    assert C.get("/api/orion/afx-art/LangPot/default/sprite.png").status_code == 404
    monkeypatch.delenv("ORION_AFX_ART")
    monkeypatch.delenv("PUBLIC", raising=False)      # no Antelope folder to look in (macOS, Linux)
    assert afx_art.art_root() is None


def test_panel_becomes_available_when_every_picture_exists(art):
    panel = afx_art.panels()["tubechild670"]
    for rel in panel["images"][1:]:
        put(art, rel)
    assert C.get("/api/orion/afx-panel", params={"effect": "tubechild670"}).json()["available"] is False
    put(art, panel["images"][0])
    put(art, panel["images"][0][:-4] + "@2x.png")
    got = C.get("/api/orion/afx-panel", params={"effect": "tubechild670"}).json()
    assert got["available"] is True and got["missing"] == [] and got["hidpi"] == [panel["images"][0]]
    listed = {p["effect"]: p["available"] for p in C.get("/api/orion/afx-panels").json()["panels"]}
    assert listed["tubechild670"] is True and listed["lang"] is False


def test_pictures_are_served_only_from_inside_the_art_folder(art):
    put(art, "Knob/default/sprite.png")
    put(art, "Knob/default/notes.txt", b"hello")
    put(art, "Knob/default/fake.png.txt", b"hello")
    ok = C.get("/api/orion/afx-art/Knob/default/sprite.png")
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert "max-age" in ok.headers["cache-control"] and ok.content == tiny_png()
    outside = art.parent / "secret.png"
    assert outside.is_file()
    refused = [
        "../secret.png", "Knob/../../secret.png", "Knob/default/../../../secret.png",
        "%2e%2e/secret.png", "..%2fsecret.png", "Knob/%2e%2e/%2e%2e/secret.png", "..%5csecret.png",
        "Knob\\..\\..\\secret.png", str(outside).replace("\\", "/"), "/" + str(outside).replace("\\", "/"),
        "file:///" + str(outside).replace("\\", "/"),
        "Knob/default/notes.txt", "Knob/default/fake.png.txt", "Knob/default/sprite.png/", "Knob/default",
        "Knob/default/sprite.PNG.exe", "Knob/default/missing.png", "", "Knob/default/sprite.png%00.txt",
    ]
    for path in refused:
        r = C.get("/api/orion/afx-art/" + path)
        assert r.status_code in (404, 400), (path, r.status_code)
        assert r.content != tiny_png(), path
    for rel in ("../secret.png", "Knob/../../secret.png", "a/./b.png", "a//b.png", "C:/x.png", "a/b.png:stream"):
        assert afx_art.art_file(rel, art) is None, rel


def test_a_link_out_of_the_art_folder_is_not_followed(art):
    link = art / "Linked"
    try:
        link.symlink_to(art.parent, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links can't be made here")
    assert afx_art.art_file("Linked/secret.png", art) is None
    assert C.get("/api/orion/afx-art/Linked/secret.png").status_code == 404


def test_newest_installed_version_is_picked(tmp_path, monkeypatch):
    monkeypatch.delenv("ORION_AFX_ART", raising=False)
    monkeypatch.setenv("PUBLIC", str(tmp_path))
    tail = Path("_internal", "resources", "stock", "images", "afx")
    for device, version in (("zentoursc", "9.9.9"), ("orionstudioiii", "2.4.5"), ("orionstudioiii", "2.4.10"),
                            ("orionstudioiii", "report_format_2.2.9")):
        (tmp_path / ".AntelopeAudio" / device / "panels" / version / tail).mkdir(parents=True)
    (tmp_path / ".AntelopeAudio" / "orionstudioiii" / "panels" / "report_format_2.2.9" / tail).rmdir()
    assert afx_art.art_root() == tmp_path / ".AntelopeAudio" / "orionstudioiii" / "panels" / "2.4.10" / tail
    import shutil
    shutil.rmtree(tmp_path / ".AntelopeAudio" / "orionstudioiii")
    assert afx_art.art_root() == tmp_path / ".AntelopeAudio" / "zentoursc" / "panels" / "9.9.9" / tail


def test_gain_reduction_meters_have_a_scale():
    """Every gain-reduction needle maps the effect's gain reduction through its printed marks:
    readings are minus dB, rising to [0, rest]."""
    panels = afx_art.panels()
    found = {}
    for eid, panel in panels.items():
        for m in panel["layout"].get("meters", []):
            if m["source"] == "gain_reduction":
                found[eid] = m
    assert set(found) == {"altec_436c", "ba6a", "bae_10dcf", "diode609", "gyratex_x", "liverpool",
                          "ssl4kbus", "staylevin"}
    for eid, m in found.items():
        marks = m["marks"]
        assert marks[-1] == [0, m["rest"]], eid
        assert all(r < 0 for r, _ in marks[:-1]) and marks[0][0] <= -20, eid
        angles = [a for _, a in marks]                       # the needle sweeps one way only
        assert angles == sorted(angles) or angles == sorted(angles, reverse=True), eid
    bad = copy.deepcopy(panels["ssl4kbus"]["layout"])
    bad["meters"][0]["marks"] = [[0, -42], [20, 42]]         # plus dB: not the convention
    with pytest.raises(afx_art.Invalid):
        afx_art.validate(bad, "ssl4kbus")
