"""Experimental: read and edit the settings of AFX effects other than Memory Cat.

Memory Cat (type 73) is the one effect whose parameter frames Antelope-Ctl has
captured and tested on the Orion; it keeps its own editor and is refused here.
For the other effects this module builds a layout of the effect's parameter
block from Antelope-Ctl's catalog (profiles/afx/*.json, never edited):

* "orion"   - byte offsets recorded from this model's own captures
              (control_encodings, parameter_observation.labelled_gui_observations;
              absolute frame offsets, block byte 0 is frame byte 20)
* "sibling" - the parameter block Antelope-Ctl confirmed on the Discrete 4 /
              Zen Go (commands.parameters: block_length and block-relative
              fields). Same effect type ids, NOT confirmed on the Orion.

A control is only listed when its offset, width and range are unambiguous in the
catalog. Bytes without a control are never changed: every write is the block
just read from the device with one control's byte(s) replaced.

NOTHING HERE HAS RUN ON HARDWARE. Both the state query and the write are sent
for effect types the Orion profile does not mark confirmed, so everything is
behind afx_ext's experimental switch, nothing is read until the user asks, and
nothing is written until the user moves a control. A write that doesn't read
back as written disables parameter writes until the app restarts.
"""
from __future__ import annotations

import threading
from typing import Protocol

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, StrictInt

from . import afx_ext, vendor_root

MEMORY_CAT = 73
BLOCK_START = 20            # frame offset of the first parameter byte
MAX_BLOCK = 64
N_CHANNELS, N_SLOTS = 32, 8
SIBLINGS = ("discrete_4_a270.json", "zen_go_sc.json", "discrete_4_sc.json")
_FIELD_TYPES = {"u8": (1, False), "i8": (1, True), "u16": (2, False), "i16": (2, True)}
_LG_ENCODINGS = {"uint8": (1, False), "int8": (1, True), "int8-candidate": (1, True),
                 "uint16-le": (2, False), "uint16-le-candidate": (2, False)}

_lock = threading.Lock()
_layouts: dict[int, dict] | None = None
writes_disabled: str | None = None      # set after a failed readback; cleared by a restart


class Refused(ValueError):
    """The request is not allowed (HTTP 400)."""


class ParamDriver(Protocol):
    def read(self, type_id: int, instance: int, n: int) -> dict: ...       # {"active": bool|None, "block": bytes}
    def write(self, type_id: int, instance: int, block: bytes) -> None: ...


# ---- layouts ------------------------------------------------------------------

def _is_int(v) -> bool:
    return type(v) is int


def _hex(v):
    try:
        return int(v, 16) if isinstance(v, str) else None
    except ValueError:
        return None


def _int_keys(d) -> dict[int, str] | None:
    """{"0": "Off", ...} -> {0: "Off", ...}; None unless every key is a whole number."""
    if not isinstance(d, dict) or not d:
        return None
    try:
        return {int(k): str(v) for k, v in d.items()}
    except (TypeError, ValueError):
        return None


def _labelled(rows) -> dict[int, str]:
    """[{raw, label|printed_label|dial_label}, ...] -> {raw: label}"""
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and _is_int(row.get("raw")):
            label = row.get("printed_label") or row.get("label") or row.get("dial_label")
            if isinstance(label, str) and label:
                out[row["raw"]] = label
    return out


def _span(lo: int, hi: int, labels: dict[int, str]) -> dict[int, str]:
    """Every value of a recorded small range, with the recorded labels where there are any."""
    return {v: labels.get(v, str(v)) for v in range(lo, hi + 1)}


def _control(cid, label, kind, offset, width, signed, lo=None, hi=None, options=None, scale=None, *, n, source):
    """A checked control, or None when anything about it is unclear."""
    if not (_is_int(offset) and width in (1, 2) and 0 <= offset and offset + width <= n):
        return None
    bits = 8 * width
    floor, ceil = (-(1 << bits - 1), (1 << bits - 1) - 1) if signed else (0, (1 << bits) - 1)
    if kind == "enum":
        if not options or not all(_is_int(v) and floor <= v <= ceil for v in options):
            return None
        lo, hi = min(options), max(options)
    elif not (_is_int(lo) and _is_int(hi) and floor <= lo < hi <= ceil):
        return None
    out = {"id": str(cid), "label": str(label or cid), "kind": kind, "offset": offset, "width": width,
           "signed": bool(signed), "min": lo, "max": hi, "source": source,
           "options": {str(v): options[v] for v in sorted(options)} if kind == "enum" else None}
    if kind == "continuous" and isinstance(scale, (int, float)) and not isinstance(scale, bool) and 0 < scale < 1:
        out["scale"] = scale            # display only: shown value = raw * scale
    return out


def _orion_n(impl: dict) -> int | None:
    """Block length from the recorded Orion parameter frame: byte 17 minus 2,
    and only if byte 4 agrees (0x12 + byte 17)."""
    po = impl.get("parameter_observation")
    if not isinstance(po, dict):
        return None
    if po.get("param_id", "0xd5") != "0xd5" or po.get("selector", "0xd5") != "0xd5":
        return None
    op, sub = _hex(po.get("opcode")), _hex(po.get("subcmd"))
    if op is None or sub is None:
        try:
            prefix = bytes.fromhex(po.get("prefix_hex") or "")
        except ValueError:
            return None
        if len(prefix) != 18 or prefix[0] != 0x70 or prefix[16] != 0xD5:
            return None
        op, sub = prefix[4], prefix[17]
    n = sub - 2
    return n if op == 0x12 + sub and n >= 1 else None


def _orion_controls(impl: dict, n: int) -> list[dict]:
    out = []
    po = impl.get("parameter_observation") if isinstance(impl.get("parameter_observation"), dict) else {}
    lgo = po.get("labelled_gui_observations") if isinstance(po.get("labelled_gui_observations"), dict) else {}

    for cid, enc in (impl.get("control_encodings") or {}).items():
        if not isinstance(enc, dict) or not _is_int(enc.get("offset")):
            continue
        offset, width, kind = enc["offset"] - BLOCK_START, enc.get("width"), enc.get("kind")
        rng = enc.get("range")
        rng = rng if isinstance(rng, list) and len(rng) == 2 and all(_is_int(v) for v in rng) else None
        if kind == "continuous":
            if rng:
                lo, hi = rng
            else:   # a signed byte seen as e.g. raw 232..12 with the reading -24..12
                raw, cand = enc.get("raw_endpoints"), enc.get("signed_endpoint_candidates")
                if not (width == 1 and isinstance(raw, list) and isinstance(cand, list) and len(raw) == len(cand) == 2
                        and all(_is_int(v) and 0 <= v <= 255 for v in raw)
                        and [v - 256 if v > 127 else v for v in raw] == cand and cand[0] < 0):
                    continue
                lo, hi = cand
            c = _control(cid, enc.get("label"), "continuous", offset, width, enc.get("signed") is True or lo < 0,
                         lo, hi, n=n, source="orion")
        elif kind in ("enum", "boolean"):
            labels = (_int_keys(enc.get("options")) or _int_keys(enc.get("wire_enum")) or _int_keys(enc.get("enum"))
                      or _labelled(enc.get("states")) or _labelled(enc.get("raw_label_observations"))
                      or _labelled(lgo.get(cid)))
            if rng and 0 <= rng[0] < rng[1] <= 31:
                labels = {**_span(*rng, labels), **labels}
            c = _control(cid, enc.get("label"), "enum", offset, width, False, options=labels, n=n, source="orion")
        else:
            continue
        if c:
            out.append(c)

    taken = {c["offset"] for c in out}
    for cid, obs in lgo.items():
        if not isinstance(obs, dict) or not _is_int(obs.get("offset")):
            continue
        offset = obs["offset"] - BLOCK_START
        rng = obs.get("observed_wire_range") or obs.get("observed_wire_endpoints")
        shape = _LG_ENCODINGS.get(obs.get("encoding"))
        if (offset in taken or shape is None or obs.get("width") != shape[0]
                or not (isinstance(rng, list) and len(rng) == 2 and all(_is_int(v) for v in rng))):
            continue
        lo, hi = rng
        if shape[1]:    # recorded as the unsigned bytes
            lo, hi = (v - 256 if v > 127 else v for v in (lo, hi))
        c = _control(cid, obs.get("label"), "continuous", offset, shape[0], shape[1], lo, hi, n=n, source="orion")
        if c:
            out.append(c)
    return out


def _sibling_block(impls: dict[str, dict]) -> tuple[int, list[dict]] | None:
    """(block length, fields) of the confirmed single-frame block sibling devices
    agree on; None if there is none or they disagree."""
    blocks = {}
    for profile in SIBLINGS:
        par = (impls.get(profile, {}).get("commands") or {}).get("parameters")
        if isinstance(par, dict):
            blocks[profile] = par
    if not blocks:
        return None
    lengths = {par.get("block_length") for par in blocks.values()}
    if (len(lengths) != 1 or not _is_int(n := lengths.pop()) or n < 1
            or any(par.get("status") != "confirmed" or par.get("bands") or par.get("state_query")
                   or par.get("read_offset") != 1 for par in blocks.values())):
        return None
    for par in blocks.values():
        fields = par.get("fields")
        if not fields and par.get("fields_from") in blocks:
            fields = blocks[par["fields_from"]].get("fields")
        if isinstance(fields, list) and fields:
            return n, fields
    return n, []


def _sibling_controls(fields: list[dict], n: int) -> list[dict]:
    out = []
    for f in fields:
        if not isinstance(f, dict) or f.get("type") not in _FIELD_TYPES or f.get("endian", "little") != "little":
            continue
        width, signed = _FIELD_TYPES[f["type"]]
        lo, hi = f.get("min"), f.get("max")
        labels = _int_keys(f.get("orion_option_candidates")) or {}
        values = f.get("values")
        if isinstance(values, list) and values and all(_is_int(v) for v in values):
            c = _control(f.get("key"), f.get("label"), "enum", f.get("offset"), width, signed,
                         options={v: labels.get(v, str(v)) for v in values}, n=n, source="sibling")
        elif labels and _is_int(lo) and _is_int(hi) and 0 <= lo < hi <= 31:
            c = _control(f.get("key"), f.get("label"), "enum", f.get("offset"), width, signed,
                         options=_span(lo, hi, labels), n=n, source="sibling")
        else:
            c = _control(f.get("key"), f.get("label"), "continuous", f.get("offset"), width, signed, lo, hi,
                         scale=f.get("scale"), n=n, source="sibling")
        if c:
            out.append(c)
    return out


def _bytes_of(c: dict) -> set[int]:
    return set(range(c["offset"], c["offset"] + c["width"]))


def _without_overlaps(controls: list[dict], reserved: set[int] = frozenset()) -> list[dict]:
    """Drop every control that shares a byte or an id with another one."""
    seen: dict[int, int] = {}
    ids: dict[str, int] = {}
    for c in controls:
        ids[c["id"]] = ids.get(c["id"], 0) + 1
        for b in _bytes_of(c):
            seen[b] = seen.get(b, 0) + 1
    return [c for c in controls
            if ids[c["id"]] == 1 and all(seen[b] == 1 and b not in reserved for b in _bytes_of(c))]


def build_layout(effect: dict, name: str) -> dict | None:
    """One catalog effect -> layout, or None when it can't be edited safely."""
    impls = {i.get("profile"): i for i in effect.get("implementations", []) if isinstance(i, dict)}
    orion = impls.get(afx_ext.PROFILE_NAME, {})
    n, sibling = _orion_n(orion), _sibling_block(impls)
    if any(((i.get("commands") or {}).get("parameters") or {}).get("bands") for i in impls.values()):
        return None                                   # banded: several frames per block (ClearQ)
    own = []
    if n is not None:
        found = _orion_controls(orion, n)
        own = _without_overlaps(found)
        claimed = set().union(*map(_bytes_of, found)) if found else set()
    elif sibling is not None:
        n, claimed = sibling[0], set()
    else:
        return None
    if not 1 <= n <= MAX_BLOCK:
        return None
    extra = []
    if sibling is not None and sibling[0] == n:       # bytes the Orion captures don't cover
        ids = {c["id"] for c in own}
        extra = [c for c in _without_overlaps(_sibling_controls(sibling[1], n), claimed) if c["id"] not in ids]
    controls = sorted(own + extra, key=lambda c: c["offset"])
    if not controls:
        return None
    return {"name": name, "n": n, "source": "sibling" if extra else "orion", "controls": controls}


def layouts() -> dict[int, dict]:
    """effect type id -> layout, for every catalog effect that has one."""
    global _layouts
    with _lock:
        if _layouts is None:
            from . import ensure_vendor_on_path
            ensure_vendor_on_path()
            from antelope.catalog import load_catalog
            known = afx_ext._catalog()
            out = {}
            for e in load_catalog(str(vendor_root() / "profiles" / "afx_effects.json")).get("effects", []):
                spec = known.get(e.get("id"))
                if spec is None or spec["type_id"] == MEMORY_CAT or spec["type_id"] in out:
                    continue
                layout = build_layout(e, spec["name"])
                if layout:
                    out[spec["type_id"]] = {"effect_id": e["id"], **layout}
            _layouts = out
        return _layouts


def decode(block: bytes, c: dict) -> int:
    return int.from_bytes(block[c["offset"]:c["offset"] + c["width"]], "little", signed=c["signed"])


# ---- service ------------------------------------------------------------------

class Params:
    def __init__(self, rack_state, driver: ParamDriver):
        self.rack_state, self.driver = rack_state, driver
        self.lock = threading.Lock()        # one parameter request at a time

    def _target(self, channel: int, slot: int):
        """-> (type id, instance, layout, linked partner's instance or None)"""
        if not afx_ext.settings()["experimental_effects"]:
            raise Refused('Effect settings are experimental. Turn on "Allow all effects" first.')
        if not (_is_int(channel) and _is_int(slot) and 0 <= channel < N_CHANNELS and 0 <= slot < N_SLOTS):
            raise Refused("There is no such effect slot.")
        rack = self.rack_state() or {}
        channels = rack.get("channels") or {}
        chain = channels.get(str(channel))
        if not chain or slot >= len(chain):
            raise Refused(f"AFX {channel + 1} hasn't been read from the Orion yet.")
        type_id, instance = chain[slot]["type"], chain[slot]["instance"]
        if not type_id:
            raise Refused("That slot is empty.")
        if type_id == MEMORY_CAT:
            raise Refused("Memory Cat has its own editor.")
        layout = layouts().get(type_id)
        if layout is None:
            raise Refused("The settings of this effect haven't been decoded, so they can't be shown or changed.")
        if not (_is_int(instance) and 0 <= instance < afx_ext.MAX_INSTANCES):
            raise Refused("The Orion reports an unexpected copy number for this effect.")
        partner = None
        links = rack.get("links") or []
        if channel // 2 < len(links) and links[channel // 2] is True:
            other = channels.get(str(channel ^ 1))
            if other and slot < len(other) and other[slot]["type"] == type_id and other[slot]["instance"] != instance:
                partner = other[slot]["instance"]
        return type_id, instance, layout, partner

    def _read(self, type_id, instance, layout):
        got = self.driver.read(type_id, instance, layout["n"])
        block = bytes(got["block"])
        if len(block) != layout["n"]:
            raise RuntimeError("The Orion sent settings of an unexpected size for this effect.")
        return got.get("active"), block

    @staticmethod
    def _view(type_id, instance, layout, active, block, mirrored=False):
        return {"type_id": type_id, "instance": instance, "name": layout["name"], "source": layout["source"],
                "n": layout["n"], "active": active, "block": block.hex(), "mirrored": mirrored,
                "controls": [{**c, "value": decode(block, c)} for c in layout["controls"]]}

    def get(self, channel: int, slot: int) -> dict:
        with self.lock:
            type_id, instance, layout, partner = self._target(channel, slot)
            active, block = self._read(type_id, instance, layout)
            return self._view(type_id, instance, layout, active, block, partner is not None)

    def set(self, channel: int, slot: int, control: str, value: int) -> dict:
        global writes_disabled
        with self.lock:
            type_id, instance, layout, partner = self._target(channel, slot)
            if writes_disabled:
                raise RuntimeError(writes_disabled)
            c = next((c for c in layout["controls"] if c["id"] == control), None)
            if c is None:
                raise Refused(f"{layout['name']} has no setting called {control!r}.")
            if not _is_int(value):
                raise Refused(f"{c['label']} needs a whole number.")
            if c["kind"] == "enum":
                if str(value) not in c["options"]:
                    raise Refused(f"{value} is not one of the choices for {c['label']}.")
            elif not c["min"] <= value <= c["max"]:
                raise Refused(f"{c['label']} must be between {c['min']} and {c['max']}; {value} was not sent.")
            _active, before = self._read(type_id, instance, layout)
            block = bytearray(before)
            block[c["offset"]:c["offset"] + c["width"]] = value.to_bytes(c["width"], "little", signed=c["signed"])
            block = bytes(block)
            targets = ([partner] if partner is not None else []) + [instance]   # partner first
            for inst in targets:
                self.driver.write(type_id, inst, block)
            active = None
            for inst in targets:
                active, got = self._read(type_id, inst, layout)
                if got != block:
                    writes_disabled = (
                        f"{layout['name']} didn't read back as written (sent {block.hex()}, the Orion reports "
                        f"{got.hex()}). Changing effect settings is switched off until you restart Orion Mixer. "
                        "Check the effect in Antelope's own software.")
                    raise RuntimeError(writes_disabled)
            return self._view(type_id, instance, layout, active, block, partner is not None)


class ParamChange(BaseModel):
    channel: StrictInt
    slot: StrictInt
    control: str
    value: StrictInt


def mount(app: FastAPI, rack_state, driver: ParamDriver) -> Params:
    service = Params(rack_state, driver)

    def guarded(fn, *args):
        try:
            return fn(*args)
        except Refused as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    @app.get("/api/orion/effect-params")
    def effect_params(channel: int, slot: int):
        return guarded(service.get, channel, slot)

    @app.post("/api/orion/effect-params")
    def set_effect_param(p: ParamChange):
        return guarded(service.set, p.channel, p.slot, p.control, p.value)

    return service
