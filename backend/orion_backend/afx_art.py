"""Effect faceplates: our own layout files plus Antelope's artwork, read in place.

The pictures (backgrounds, knob strips, switches) belong to Antelope and are
NOT part of this project. They are served straight from the folder Antelope's
own launcher installs on this computer and are never copied anywhere. Where
that folder doesn't exist (macOS, Linux, CI, a PC without Antelope's software)
every panel reports `available: false` and the app keeps its plain sliders.

What this project does ship is one layout file per effect, panels/<effect id>.json:
where each control sits on the background and which picture shows it.

    {"effect": "<afx_params effect id>", "notes": "...",
     "background": "Folder/default/background.png", "width": px, "height": px,
     "controls": [control, ...],
     "static": [{"image", "x", "y", optional "scale", "bypassed": picture shown
                 instead while the effect is bypassed}, ...],
     "variants": {"control": "<id>", "faces": [{"value": raw, "name": "...",
                  "background", "width", "height", "controls", "static"}, ...]}}

`variants` is optional: for an effect whose whole faceplate depends on one
setting (the guitar amp's model), the face whose `value` equals that control's
value replaces the top-level face.

A control: {"control": "<afx_params control id>", "kind": "knob" | "stepped" |
"switch" | "slider", "x", "y" (top-left on the background, natural px),
"frame_w", "frame_h" (size of one frame / picture in its file), optional "scale"
(drawn size = frame size x scale), "invert", "values", "label"} plus exactly
one way of drawing it:

    "image" + "frames" + "axis"   a strip of frames stacked along x or y;
        optional "frame_min" / "frame_max": the frames shown at the setting's
        min and max. Antelope's knob strips are a full turn (frame i = i/frames
        of a turn clockwise), so a knob uses part of the strip and may run
        through the end: frame_max can exceed `frames` and wraps around.
    "images": [...]               one picture per frame
    "pointer" + "angle_min" + "angle_max" (+ "under": [...], "over": [...])
                                  a picture turned around the centre of the box,
                                  degrees clockwise from how it is drawn, with
                                  still pictures below / above it. Instead of
                                  the two ends, "angles": [...] gives the angle
                                  of each value in `values` (uneven scales)
    "handle" + "axis" + "travel"  a picture that slides `travel` px from x, y

The value picks the frame (angle, position) linearly between the parameter's
min and max, frame 0 = min; "invert" swaps the ends. With "values" (raw values
in frame order) the control only ever takes those values.

Layouts are checked against afx_params when loaded; one that fails is not served.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from pathlib import Path, PurePosixPath

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from . import afx_params

ART_TAIL = ("_internal", "resources", "stock", "images", "afx")
PREFERRED_DEVICE = "orionstudioiii"
KINDS = ("knob", "stepped", "switch", "slider")
MAX_SIDE = 4096
CACHE = "private, max-age=2592000"       # 30 days; the files only change with Antelope's installer

_FACE_KEYS = {"background", "width", "height", "controls", "static"}
_TOP_KEYS = _FACE_KEYS | {"effect", "notes", "variants"}
_CONTROL_KEYS = {"control", "kind", "x", "y", "frame_w", "frame_h", "scale", "invert", "values", "label",
                 "image", "frames", "axis", "frame_min", "frame_max", "images", "pointer", "angle_min", "angle_max", "angles", "under", "over",
                 "handle", "travel"}
_SEGMENT = re.compile(r"^[A-Za-z0-9_@+\-. ]+$")

_lock = threading.Lock()
_panels: dict[str, dict] | None = None


class Invalid(ValueError):
    """A layout file is not usable."""


# ---- where the artwork is ---------------------------------------------------------

def panels_dir() -> Path:
    """Our layout files (bundled next to the code when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / "orion_backend" / "panels"
    return Path(__file__).resolve().parent / "panels"


def _version_key(path: Path):
    """.../panels/<version>/_internal/... -> sortable version (2.4.5 > 2.4.10 is wrong as text)."""
    version = path.parents[len(ART_TAIL) - 1].name
    nums = [int(n) for n in re.findall(r"\d+", version)]
    return (bool(re.fullmatch(r"[\d.]+", version)), nums, version)


def art_root() -> Path | None:
    """Antelope's own afx image folder on this computer, or None."""
    env = os.environ.get("ORION_AFX_ART")
    if env:
        root = Path(env)
        return root if root.is_dir() else None
    public = os.environ.get("PUBLIC")
    base = Path(public) / ".AntelopeAudio" if public else None
    if base is None or not base.is_dir():
        return None
    tail = "/".join(("panels", "*") + ART_TAIL)
    try:
        for pattern in (f"{PREFERRED_DEVICE}/{tail}", f"*/{tail}"):
            found = [p for p in base.glob(pattern) if p.is_dir()]
            if found:
                return max(found, key=_version_key)
    except OSError:
        pass
    return None


def _clean(rel) -> PurePosixPath | None:
    """A relative .png path with plain segments, or None."""
    if not isinstance(rel, str) or not rel or len(rel) > 240 or "\\" in rel or rel.startswith("/"):
        return None
    parts = rel.split("/")
    if not rel.lower().endswith(".png") or any(not _SEGMENT.match(p) or p.startswith(".") or p.endswith(".")
                                                for p in parts):
        return None
    return PurePosixPath(*parts)


def art_file(rel, root: Path | None = None) -> Path | None:
    """The picture `rel` under the art root, or None. Never a path outside the root."""
    root = root or art_root()
    clean = _clean(rel)
    if root is None or clean is None:
        return None
    try:
        base = root.resolve()
        path = (base / clean).resolve()
        if base != path and base in path.parents and path.is_file():
            return path
    except OSError:
        pass
    return None


# ---- layouts ---------------------------------------------------------------------

def _need(ok, why):
    if not ok:
        raise Invalid(why)


def _int(v, lo, hi) -> bool:
    return type(v) is int and lo <= v <= hi


def _num(v, lo, hi) -> bool:
    return type(v) in (int, float) and lo <= v <= hi


def _image(v, what):
    _need(_clean(v) is not None, f"{what}: {v!r} is not a relative .png path")
    return v


def _check_control(c, params: dict[str, dict], where: str) -> set[str]:
    """Checks one control; returns the pictures it uses."""
    _need(isinstance(c, dict), f"{where}: not an object")
    cid = c.get("control")
    where = f"{where} ({cid})"
    _need(not set(c) - _CONTROL_KEYS, f"{where}: unknown keys {sorted(set(c) - _CONTROL_KEYS)}")
    p = params.get(cid) if isinstance(cid, str) else None
    _need(p is not None, f"{where}: the effect has no setting with this id")
    _need(c.get("kind") in KINDS, f"{where}: kind must be one of {KINDS}")
    _need(_int(c.get("x"), -MAX_SIDE, MAX_SIDE) and _int(c.get("y"), -MAX_SIDE, MAX_SIDE), f"{where}: x / y")
    _need(_int(c.get("frame_w"), 1, MAX_SIDE) and _int(c.get("frame_h"), 1, MAX_SIDE), f"{where}: frame_w / frame_h")
    _need(type(c.get("invert", False)) is bool, f"{where}: invert")
    _need(_num(c.get("scale", 1), 0.05, 8), f"{where}: scale")
    _need(isinstance(c.get("label", ""), str), f"{where}: label")

    ways = [k for k in ("image", "images", "pointer", "handle") if k in c]
    _need(len(ways) == 1, f"{where}: needs exactly one of image, images, pointer, handle")
    way, images, frames = ways[0], set(), None
    allowed = {"image": {"frames", "axis", "frame_min", "frame_max"}, "images": set(), "pointer": {"angle_min", "angle_max", "angles", "under", "over"},
               "handle": {"axis", "travel"}}[way]
    extra = (set(c) & {"frames", "axis", "frame_min", "frame_max", "angle_min", "angle_max", "angles", "under", "over", "travel"}) - allowed
    _need(not extra, f"{where}: {sorted(extra)} don't go with {way!r}")
    if way == "image":
        images.add(_image(c["image"], where))
        frames = c.get("frames")
        _need(_int(frames, 2, 1024) and c.get("axis") in ("x", "y"), f"{where}: frames / axis")
        lo, hi = c.get("frame_min", 0), c.get("frame_max", frames - 1)
        _need(_int(lo, 0, frames - 1) and _int(hi, -frames, 2 * frames) and lo != hi and abs(hi - lo) <= frames,
              f"{where}: frame_min / frame_max")
    elif way == "images":
        _need(isinstance(c["images"], list) and 2 <= len(c["images"]) <= 64, f"{where}: images")
        images.update(_image(i, where) for i in c["images"])
        frames = len(c["images"])
    elif way == "pointer":
        images.add(_image(c["pointer"], where))
        for k in ("under", "over"):
            _need(isinstance(c.get(k, []), list) and len(c.get(k, [])) <= 4, f"{where}: {k} must be a short list")
            images.update(_image(i, where) for i in c.get(k, []))
        if "angles" in c:
            _need("angle_min" not in c and "angle_max" not in c and isinstance(c["angles"], list)
                  and isinstance(c.get("values"), list) and len(c["angles"]) == len(c["values"])
                  and all(_num(a, -720, 720) for a in c["angles"]), f"{where}: angles needs one angle per value")
        else:
            _need(_num(c.get("angle_min"), -720, 720) and _num(c.get("angle_max"), -720, 720)
                  and c["angle_min"] != c["angle_max"], f"{where}: angle_min / angle_max")
    else:
        images.add(_image(c["handle"], where))
        _need(c.get("axis") in ("x", "y") and _int(c.get("travel"), -MAX_SIDE, MAX_SIDE) and c["travel"] != 0,
              f"{where}: axis / travel")

    values = c.get("values")
    if values is not None:
        _need(isinstance(values, list) and len(values) >= 2 and all(type(v) is int for v in values)
              and len(set(values)) == len(values), f"{where}: values must be different whole numbers")
        if p["kind"] == "enum":
            _need(all(str(v) in p["options"] for v in values), f"{where}: values the setting doesn't have")
        else:
            _need(all(p["min"] <= v <= p["max"] for v in values), f"{where}: values outside {p['min']}..{p['max']}")
        if way == "images":
            _need(len(values) == frames, f"{where}: {frames} images but {len(values)} values")
        elif way == "image":
            _need(len(values) - 1 <= abs(c.get("frame_max", frames - 1) - c.get("frame_min", 0)),
                  f"{where}: more values than frames")
    else:
        _need(p["kind"] != "enum", f"{where}: a setting with fixed choices needs values")
        if way == "images":
            _need(p["max"] - p["min"] + 1 == frames,
                  f"{where}: {frames} images for {p['max'] - p['min'] + 1} values; list the values")
    return images


def _check_face(face, params: dict[str, dict], where: str) -> set[str]:
    _need(isinstance(face, dict), f"{where}: not an object")
    images = {_image(face.get("background"), f"{where} background")}
    _need(_int(face.get("width"), 1, MAX_SIDE) and _int(face.get("height"), 1, MAX_SIDE), f"{where}: width / height")
    controls = face.get("controls")
    _need(isinstance(controls, list), f"{where}: controls must be a list")
    seen = set()
    for i, c in enumerate(controls):
        images |= _check_control(c, params, f"{where} control {i}")
        _need(c["control"] not in seen, f"{where}: {c['control']} appears twice")
        seen.add(c["control"])
    static = face.get("static", [])
    _need(isinstance(static, list), f"{where}: static must be a list")
    for i, s in enumerate(static):
        _need(isinstance(s, dict) and {"image", "x", "y"} <= set(s) <= {"image", "x", "y", "bypassed", "scale"}
              and _int(s["x"], -MAX_SIDE, MAX_SIDE) and _int(s["y"], -MAX_SIDE, MAX_SIDE)
              and _num(s.get("scale", 1), 0.05, 8), f"{where} static {i}: needs image, x, y")
        images.update(_image(s[k], f"{where} static {i}") for k in ("image", "bypassed") if k in s)
    return images


def validate(layout, effect_id: str | None = None) -> tuple[int, set[str]]:
    """-> (effect type id, every picture the layout uses); raises Invalid."""
    _need(isinstance(layout, dict), "not an object")
    _need(not set(layout) - _TOP_KEYS, f"unknown keys {sorted(set(layout) - _TOP_KEYS)}")
    effect = layout.get("effect")
    _need(isinstance(effect, str) and (effect_id is None or effect == effect_id),
          f"effect {effect!r} doesn't match the file name")
    found = next(((t, l) for t, l in afx_params.layouts().items() if l["effect_id"] == effect), None)
    _need(found is not None, f"{effect}: no editable settings are known for this effect")
    type_id, params = found[0], {c["id"]: c for c in found[1]["controls"]}
    _need(isinstance(layout.get("notes", ""), str), "notes must be text")
    images = _check_face(layout, params, "panel")
    variants = layout.get("variants")
    if variants is not None:
        _need(isinstance(variants, dict) and set(variants) == {"control", "faces"}, "variants: needs control and faces")
        p = params.get(variants["control"]) if isinstance(variants["control"], str) else None
        _need(p is not None, "variants: the effect has no setting with this id")
        _need(isinstance(variants["faces"], list) and variants["faces"], "variants: faces must be a list")
        seen = set()
        for i, face in enumerate(variants["faces"]):
            where = f"face {i}"
            _need(isinstance(face, dict) and not set(face) - (_FACE_KEYS | {"value", "name"}), f"{where}: unknown keys")
            v = face.get("value")
            _need(type(v) is int and p["min"] <= v <= p["max"] and v not in seen, f"{where}: value")
            _need(isinstance(face.get("name", ""), str), f"{where}: name")
            seen.add(v)
            _need(all(c.get("control") != variants["control"] for c in face.get("controls") or [] if isinstance(c, dict)),
                  f"{where}: the control that picks the face can't sit on a face")
            images |= _check_face(face, params, where)
        _need(all(c["control"] != variants["control"] for c in layout["controls"]),
              "variants: the control that picks the face can't sit on a face")
    return type_id, images


def load_file(path: Path) -> dict:
    """One checked layout file -> {"layout", "type_id", "images"}; raises Invalid."""
    try:
        layout = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Invalid(f"{path.name}: {e}") from None
    try:
        type_id, images = validate(layout, path.stem)
    except Invalid as e:
        raise Invalid(f"{path.name}: {e}") from None
    return {"layout": layout, "type_id": type_id, "images": sorted(images)}


def panels() -> dict[str, dict]:
    """effect id -> checked layout, for every layout file that passes."""
    global _panels
    with _lock:
        if _panels is None:
            out = {}
            folder = panels_dir()
            for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
                try:
                    out[path.stem] = load_file(path)
                except Invalid as e:
                    print(f"[afx_art] layout not served: {e}", file=sys.stderr)
            _panels = out
        return _panels


def _hidpi(rel: str) -> str:
    return rel[:-4] + "@2x.png"


def status(panel: dict, root: Path | None) -> dict:
    """Which of a layout's pictures are on this computer."""
    missing = [i for i in panel["images"] if art_file(i, root) is None]
    return {"available": root is not None and not missing, "missing": missing,
            # pictures that also exist at twice the size, as <name>@2x.png
            "hidpi": [i for i in panel["images"] if root is not None and art_file(_hidpi(i), root) is not None]}


# ---- HTTP ------------------------------------------------------------------------

def mount(app: FastAPI):
    @app.get("/api/orion/afx-panels")
    def afx_panels():
        root = art_root()
        return {"art": root is not None,
                "panels": [{"effect": eid, "type_id": p["type_id"], "available": status(p, root)["available"]}
                           for eid, p in panels().items()]}

    @app.get("/api/orion/afx-panel")
    def afx_panel(effect: str | None = None, type: int | None = None):
        found = panels()
        panel = found.get(effect) if effect is not None else next(
            (p for p in found.values() if p["type_id"] == type), None)
        if panel is None:
            raise HTTPException(status_code=404, detail="There is no panel layout for this effect.")
        return {**panel["layout"], "type_id": panel["type_id"], **status(panel, art_root())}

    @app.get("/api/orion/afx-art/{path:path}")
    def afx_art(path: str):
        file = art_file(path)
        if file is None:
            raise HTTPException(status_code=404, detail="No such picture.")
        return FileResponse(file, media_type="image/png", headers={"Cache-Control": CACHE})
