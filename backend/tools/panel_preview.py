"""Dev tool for writing effect panel layouts (backend/orion_backend/panels/*.json).

Needs Pillow (requirements-dev.txt) and Antelope's artwork on this computer.
The app never imports this. Antelope's pictures are only read; everything this
writes is a throwaway preview, so --out must be a scratch folder OUTSIDE the
repository (the tool refuses a folder inside it).

    # the faceplate with every control at its middle (or --pos 0..1, --set id=raw)
    python backend/tools/panel_preview.py tubechild670 --out %TEMP%/panels
    python backend/tools/panel_preview.py guitar_amp --face 2 --pos 0 --grid 50 --out ...

    # size of a picture and, for a strip of frames, how many frames it holds
    python backend/tools/panel_preview.py --measure Tubechild670BigPot/default/sprite.png

    # a few frames of a strip (or several pictures) side by side, to see which end is the minimum
    python backend/tools/panel_preview.py --sheet LangPot/default/sprite.png --out ...

    # meters: output needles at a level in dBFS (default: at rest); --bypassed shows the bypass pictures
    python backend/tools/panel_preview.py uad_1176 --level -18 --out ...
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import math

from PIL import Image, ImageChops, ImageDraw

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from orion_backend import afx_art, afx_params  # noqa: E402


def fraction(c: dict, p: dict, value: int) -> float:
    """0..1 position of a control for a raw value (the UI's PluginPanel does the same)."""
    values = c.get("values")
    if values:
        i = min(range(len(values)), key=lambda k: abs(values[k] - value))
        f = i / (len(values) - 1)
    else:
        f = (min(p["max"], max(p["min"], value)) - p["min"]) / (p["max"] - p["min"])
    return 1 - f if c.get("invert") else f


def _open(rel: str, root: Path) -> Image.Image:
    path = afx_art.art_file(rel, root)
    if path is None:
        sys.exit(f"picture not found under {root}: {rel}")
    return Image.open(path).convert("RGBA")


def _frame(strip: Image.Image, c: dict, index: int) -> Image.Image:
    w, h = c["frame_w"], c["frame_h"]
    x, y = (index * w, 0) if c["axis"] == "x" else (0, index * h)
    return strip.crop((x, y, x + w, y + h))


def draw_control(canvas: Image.Image, c: dict, p: dict, value: int, root: Path):
    f = fraction(c, p, value)
    x, y, scale = c["x"], c["y"], c.get("scale", 1)

    def put(img, dx=0, dy=0):
        if scale != 1:
            img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
        _paste(canvas, img, x + dx, y + dy)

    if "image" in c:
        lo, hi = c.get("frame_min", 0), c.get("frame_max", c["frames"] - 1)
        put(_frame(_open(c["image"], root), c, round(lo + f * (hi - lo)) % c["frames"]))
    elif "images" in c:
        put(_open(c["images"][round(f * (len(c["images"]) - 1))], root))
    elif "pointer" in c:
        for rel in c.get("under", []):
            put(_open(rel, root))
        if "angles" in c:
            angle = c["angles"][round(f * (len(c["angles"]) - 1))]
        else:
            angle = c["angle_min"] + f * (c["angle_max"] - c["angle_min"])
        put(_open(c["pointer"], root).rotate(-angle, resample=Image.BICUBIC))
        for rel in c.get("over", []):
            put(_open(rel, root))
    else:
        d = round(f * c["travel"])
        put(_open(c["handle"], root), d if c["axis"] == "x" else 0, d if c["axis"] == "y" else 0)


ZERO_VU_DBFS = -18      # the UI's assumption (PluginPanel.svelte): 0 VU = -18 dBFS


def needle_angle(m: dict, vu: float | None) -> float:
    """Angle of a needle for a reading in VU (None = no signal); PluginPanel does the same."""
    marks = m.get("marks")
    if vu is None or not marks:
        return m["rest"]
    if vu >= marks[-1][0]:
        return marks[-1][1]
    if vu < marks[0][0]:        # below the printed scale: amplitude-linear down to the rest position
        f = 10 ** ((vu - marks[0][0]) / 20)
        return m["rest"] + f * (marks[0][1] - m["rest"])
    for (r0, a0), (r1, a1) in zip(marks, marks[1:]):
        if r0 <= vu <= r1:
            return a0 + (vu - r0) / (r1 - r0) * (a1 - a0)
    return marks[-1][1]


def draw_meter(canvas: Image.Image, m: dict, vu: float | None, root: Path):
    k = m.get("scale", 1)
    img = _open(m["image"], root)
    if k != 1:
        img = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)
    px, py = m.get("pivot_x", m["frame_w"] / 2) * k, m.get("pivot_y", m["frame_h"]) * k
    w, h = img.size
    r = math.ceil(max(math.hypot(a, b) for a in (px, w - px) for b in (py, h - py))) + 2
    pad = Image.new("RGBA", (2 * r, 2 * r), (0, 0, 0, 0))
    pad.paste(img, (round(r - px), round(r - py)))
    pad = pad.rotate(-needle_angle(m, vu), resample=Image.BICUBIC, center=(r, r))
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer.paste(pad, (round(m["x"] - r), round(m["y"] - r)))
    clip = m.get("clip")
    if clip:
        cimg, ck = _open(clip["image"], root), clip.get("scale", 1)
        if ck != 1:
            cimg = cimg.resize((round(cimg.width * ck), round(cimg.height * ck)), Image.LANCZOS)
        window = Image.new("L", canvas.size, 0)
        window.paste(cimg.getchannel("A"), (clip["x"], clip["y"]))
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), window))
    canvas.alpha_composite(layer)


def _paste(canvas: Image.Image, img: Image.Image, x: int, y: int):
    """alpha_composite that tolerates pictures hanging over the edge."""
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer.paste(img, (x, y))
    canvas.alpha_composite(layer)


def face_of(layout: dict, value: int | None) -> dict:
    variants = layout.get("variants")
    if variants and value is not None:
        for face in variants["faces"]:
            if face["value"] == value:
                return face
    return layout


def compose(effect: str, out: Path, pos: float | None, sets: dict[str, int], face_value: int | None,
            grid: int, boxes: bool, crop: tuple[int, int, int, int] | None = None, zoom: float = 1,
            level: float | None = None, bypassed: bool = False) -> Path:
    root = afx_art.art_root()
    if root is None:
        sys.exit("Antelope's artwork was not found on this computer (set ORION_AFX_ART to its afx folder).")
    panel = afx_art.load_file(afx_art.panels_dir() / f"{effect}.json")
    layout = panel["layout"]
    params = {c["id"]: c for c in afx_params.layouts()[panel["type_id"]]["controls"]}
    face = face_of(layout, face_value)
    canvas = Image.new("RGBA", (face["width"], face["height"]), (0, 0, 0, 255))
    bg = _open(face["background"], root)
    if bg.size != canvas.size:
        print(f"note: background is {bg.size}, drawn at the layout's {canvas.size}")
        bg = bg.resize(canvas.size, Image.LANCZOS)
    _paste(canvas, bg, 0, 0)
    for s in face.get("static", []):
        img, k = _open(s["bypassed"] if bypassed and "bypassed" in s else s["image"], root), s.get("scale", 1)
        _paste(canvas, img if k == 1 else img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS),
               s["x"], s["y"])
    for m in face.get("meters", []):
        output = m["source"] == "output"
        sc = m.get("source_control")
        if sc:
            v = sets.get(sc["control"])
            output = v is not None and v in sc["output"]
        vu = None if level is None or not output else level - ZERO_VU_DBFS
        draw_meter(canvas, m, vu, root)
    for c in face["controls"]:
        p = params[c["control"]]
        value = sets.get(c["control"])
        if value is None:
            f = 0.5 if pos is None else pos
            if c.get("values"):
                value = c["values"][round((1 - f if c.get("invert") else f) * (len(c["values"]) - 1))]
            else:
                value = round(p["min"] + (1 - f if c.get("invert") else f) * (p["max"] - p["min"]))
        draw_control(canvas, c, p, value, root)
        if boxes:
            k = c.get("scale", 1)
            ImageDraw.Draw(canvas).rectangle((c["x"], c["y"], c["x"] + round(c["frame_w"] * k) - 1,
                                              c["y"] + round(c["frame_h"] * k) - 1), outline=(0, 255, 0, 255))
    if grid:
        d = ImageDraw.Draw(canvas)
        for gx in range(0, canvas.width, grid):
            d.line((gx, 0, gx, canvas.height), fill=(255, 0, 255, 110))
            d.text((gx + 2, 1), str(gx), fill=(255, 255, 0, 255))
        for gy in range(0, canvas.height, grid):
            d.line((0, gy, canvas.width, gy), fill=(255, 0, 255, 110))
            d.text((1, gy + 1), str(gy), fill=(255, 255, 0, 255))
    name = effect + (f"_face{face_value}" if face_value is not None else "") + \
        ("" if pos is None else f"_pos{round(pos * 100)}") + ("_grid" if grid or boxes else "") +         ("" if level is None else f"_level{round(level)}") + ("_bypassed" if bypassed else "")
    if crop:
        x, y, w, h = crop
        canvas = canvas.crop((x, y, x + w, y + h))
        name += f"_crop{x}_{y}"
    if zoom != 1:
        canvas = canvas.resize((round(canvas.width * zoom), round(canvas.height * zoom)), Image.LANCZOS)
    return save(canvas, out, name)


def save(img: Image.Image, out: Path, name: str) -> Path:
    out = out.resolve()
    if out == REPO or REPO in out.parents:
        sys.exit("--out must be outside the repository: Antelope's artwork must never be written into it.")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.png"
    img.save(path)
    print(path)
    return path


# ---- measuring -------------------------------------------------------------------

def _resolve(image: str) -> Path:
    path = Path(image)
    if path.is_file():
        return path
    found = afx_art.art_file(image)
    if found is None:
        sys.exit(f"not found: {image}")
    return found


def infer_frames(img: Image.Image) -> dict | None:
    """Frames of a strip stacked along one axis, assuming square frames: the
    grid must divide evenly and neighbouring frames must differ."""
    w, h = img.size
    if w == h:
        return None
    axis, side, length = ("x", h, w) if w > h else ("y", w, h)
    if length % side:
        return None
    n = length // side
    rgba = img.convert("RGBA")

    def frame(i):
        return rgba.crop((i * side, 0, (i + 1) * side, side) if axis == "x" else (0, i * side, side, (i + 1) * side))

    same = sum(ImageChops.difference(frame(i), frame(i + 1)).getbbox() is None for i in range(n - 1))
    return {"axis": axis, "frames": n, "frame_w": side, "frame_h": side, "identical_neighbours": same}


def measure(image: str):
    path = _resolve(image)
    img = Image.open(path)
    print(f"{path.name}: {img.width} x {img.height} px, {img.mode}")
    bbox = img.convert("RGBA").getbbox()
    print(f"  drawn area (non-transparent): {bbox}")
    if (path.parent / (path.stem + "@2x.png")).is_file():
        print("  has an @2x version")
    got = infer_frames(img)
    if got is None:
        print("  not a strip of square frames (a single picture, or frames that aren't square)")
    else:
        note = "" if got["identical_neighbours"] == 0 else f"  ({got['identical_neighbours']} neighbouring pairs are identical)"
        print(f"  strip along {got['axis']}: {got['frames']} frames of {got['frame_w']} x {got['frame_h']}{note}")
        print(f'  "frames": {got["frames"]}, "frame_w": {got["frame_w"]}, "frame_h": {got["frame_h"]}, "axis": "{got["axis"]}"')


def sheet(images: list[str], out: Path, frames: int | None, picks: int):
    """A few frames of a strip, or several pictures, side by side on grey."""
    tiles = []
    for image in images:
        img = Image.open(_resolve(image)).convert("RGBA")
        got = infer_frames(img)
        if got is None and frames is None:
            tiles.append((Path(image).parent.parent.name + "/" + Path(image).stem, img))
            continue
        n = frames or got["frames"]
        axis = "x" if img.width > img.height else "y"
        fw, fh = (img.width // n, img.height) if axis == "x" else (img.width, img.height // n)
        for i in sorted({round(k * (n - 1) / (picks - 1)) for k in range(picks)}):
            box = (i * fw, 0, (i + 1) * fw, fh) if axis == "x" else (0, i * fh, fw, (i + 1) * fh)
            tiles.append((f"frame {i}", img.crop(box)))
    scale = 2 if max(t.height for _, t in tiles) < 100 else 1
    tiles = [(n, t.resize((t.width * scale, t.height * scale), Image.NEAREST)) for n, t in tiles]
    w = sum(max(t.width, 70) + 10 for _, t in tiles) + 10
    h = max(t.height for _, t in tiles) + 30
    canvas = Image.new("RGBA", (w, h), (110, 110, 110, 255))
    d, x = ImageDraw.Draw(canvas), 10
    for name, t in tiles:
        canvas.alpha_composite(t, (x, 20))
        d.text((x, 4), name[-24:], fill=(255, 255, 0, 255))
        x += max(t.width, 70) + 10
    save(canvas, out, "sheet_" + "_".join(Path(i).parent.parent.name for i in images)[:80])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("effect", nargs="?", help="effect id (the layout file's name)")
    ap.add_argument("--out", type=Path, help="scratch folder for the preview (outside the repository)")
    ap.add_argument("--pos", type=float, help="every control at this position, 0 = min .. 1 = max (default 0.5)")
    ap.add_argument("--set", action="append", default=[], metavar="ID=RAW", help="one control at a raw value")
    ap.add_argument("--face", type=int, help="for a layout with variants: the value that picks the face")
    ap.add_argument("--grid", type=int, default=0, metavar="PX", help="draw a coordinate grid every PX pixels")
    ap.add_argument("--boxes", action="store_true", help="outline each control's box")
    ap.add_argument("--crop", metavar="X,Y,W,H", help="only this part of the preview")
    ap.add_argument("--zoom", type=float, default=1, help="enlarge the preview (to check a knob against its scale)")
    ap.add_argument("--level", type=float, help="output level in dBFS for the meters (default: no signal)")
    ap.add_argument("--bypassed", action="store_true", help="draw the bypass pictures")
    ap.add_argument("--measure", metavar="IMAGE", help="print a picture's size and inferred frames")
    ap.add_argument("--sheet", nargs="+", metavar="IMAGE", help="frames of a strip / several pictures side by side")
    ap.add_argument("--frames", type=int, help="with --sheet: frame count, if it can't be inferred")
    ap.add_argument("--picks", type=int, default=5, help="with --sheet: how many frames to show")
    a = ap.parse_args()
    if a.measure:
        return measure(a.measure)
    if not a.out:
        ap.error("--out is needed")
    if a.sheet:
        return sheet(a.sheet, a.out, a.frames, max(2, a.picks))
    if not a.effect:
        ap.error("an effect id is needed")
    sets = {}
    for item in a.set:
        key, _, raw = item.partition("=")
        sets[key] = int(raw)
    crop = tuple(int(n) for n in a.crop.split(",")) if a.crop else None
    compose(a.effect, a.out, a.pos, sets, a.face, a.grid, a.boxes, crop, a.zoom, a.level, a.bypassed)


if __name__ == "__main__":
    main()
