"""Experimental: load any AFX effect whose type id is known, not only the five
Antelope-Ctl has captured.

Antelope-Ctl limits loading to five effects (antelope.afx.load_effects checks a
fixed list), because those are the only loads captured and tested on hardware.
The chain command itself is the same for every effect: eight (type, instance)
pairs. With the experimental switch ON, this module widens load_effects to:

* every catalog effect that has an Orion type id (profiles/afx_effects.json)
* catalog effects whose id is only recorded for a sibling device (Discrete 4,
  Zen Go). Antelope uses one id space across devices: every effect recorded
  for both the Orion and a sibling has the same id (103 of 103 pairs, checked
  2026-12-01), and all 42 sibling-only ids exist in this Orion's own instance
  table. The owner's rack agrees too (guitar amp + cab, Lang EQ, VEQ-432C).
* effect types the owner has named themselves (seen in their own rack)

THESE LOADS ARE NOT HARDWARE-CONFIRMED. The owner (Cameron) chose to enable
them on 2026-12-01, knowing an untested load could be refused or hang the
Orion until a power cycle. Everything else stays as Antelope-Ctl does it: the
device's own remaining-instance table is checked before a load, and the rack
is read back and compared after every write (a mismatch disables rack writes).
Parameters of these effects are NOT decoded; they load with their defaults.

The switch is OFF by default and stored in ~/.orion-mixer/settings.json. The
vendored submodule is not edited: like winhid.py, this replaces one function
on the imported module.
"""
from __future__ import annotations

import json
import threading

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import ensure_vendor_on_path, vendor_root

PROFILE_NAME = "orion_studio_sc.json"
MAX_INSTANCES = 16          # the unit reports at most 16 remaining copies of any effect
_lock = threading.Lock()
_original = None
_catalog_types: dict[str, dict] | None = None


def _settings_path():
    from .console import state_dir
    return state_dir() / "settings.json"


def settings() -> dict:
    try:
        data = json.loads(_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    names = {int(t): str(n) for t, n in (data.get("effect_names") or {}).items()}
    return {"experimental_effects": bool(data.get("experimental_effects")), "effect_names": names}


def _save(data: dict):
    _settings_path().write_text(json.dumps(
        {"experimental_effects": data["experimental_effects"],
         "effect_names": {str(t): n for t, n in data["effect_names"].items()}}), encoding="utf-8")


def _pretty(effect: dict) -> str:
    name = effect["name"]
    if name == effect["id"] and name.islower():     # the catalog has no display name yet
        import re
        words = re.sub(r"(?<=[a-z])(?=\d)", " ", name.replace("_", " ")).split()
        return " ".join(w.upper() if w in ("ssl", "api", "bae", "rd", "ba", "mg", "uad", "mp", "veq")
                        else w.capitalize() for w in words)
    return name


def _catalog() -> dict[str, dict]:
    """effect id -> {type_id, name, category, sibling} for every catalog effect
    with a type id: the Orion's own, else the id sibling devices agree on."""
    global _catalog_types
    if _catalog_types is None:
        from antelope.catalog import load_catalog
        from webui.afx_catalog import MENU_CATEGORIES
        out = {}
        for e in load_catalog(str(vendor_root() / "profiles" / "afx_effects.json")).get("effects", []):
            ids = {i.get("profile"): i["type_id"] for i in e.get("implementations", [])
                   if type(i.get("type_id")) is int}
            own, others = ids.get(PROFILE_NAME), {t for p, t in ids.items() if p != PROFILE_NAME}
            if own is None and len(others) != 1:
                continue                             # unknown, or the siblings disagree
            out[e["id"]] = {"type_id": own if own is not None else others.pop(),
                            "name": _pretty(e), "sibling": own is None,
                            "category": MENU_CATEGORIES.get(e.get("category"), "Other")}
        _catalog_types = out
    return _catalog_types


def custom_id(type_id: int) -> str:
    return f"type_{type_id}"


def extended(base: dict) -> dict:
    """The vendor's loadable effects plus the experimental ones, if switched on."""
    cfg = settings()
    if not cfg["experimental_effects"]:
        return base
    out = dict(base)
    taken = {spec["type_id"] for spec in base.values()}
    extra = {**{eid: spec for eid, spec in _catalog().items()},
             **{custom_id(t): {"type_id": t, "name": n} for t, n in cfg["effect_names"].items()}}
    for eid, spec in extra.items():
        if eid in out or spec["type_id"] in taken or not 1 <= spec["type_id"] <= 255:
            continue
        taken.add(spec["type_id"])
        out[eid] = {"type_id": spec["type_id"], "name": spec["name"],
                    "instance_indices": list(range(MAX_INSTANCES)), "experimental": True}
    return out


def install():
    """Route antelope.afx.load_effects through extended(). Idempotent."""
    global _original
    ensure_vendor_on_path()
    from antelope import afx
    with _lock:
        if _original is None:
            _original = afx.load_effects
            afx.load_effects = lambda profile: extended(_original(profile))


def extra_choices() -> list[dict]:
    """Picker entries Antelope-Ctl's own list can't provide: effects identified
    by a sibling device's id, and effect types the owner named."""
    cfg = settings()
    on = cfg["experimental_effects"]
    catalog_types = {spec["type_id"] for spec in _catalog().values()}
    out = [{"id": eid, "name": spec["name"], "category": spec["category"],
            "type_id": spec["type_id"], "loadable": on}
           for eid, spec in sorted(_catalog().items(), key=lambda kv: kv[1]["name"].casefold())
           if spec["sibling"]]
    return out + [{"id": custom_id(t), "name": n, "category": "Your effects", "type_id": t,
                   "loadable": on}
                  for t, n in sorted(cfg["effect_names"].items()) if t not in catalog_types]


# ---- HTTP -------------------------------------------------------------------

class Experimental(BaseModel):
    enabled: bool


class EffectName(BaseModel):
    type_id: int
    name: str


def mount(app: FastAPI):
    install()

    def state():
        cfg = settings()
        return {"experimental": cfg["experimental_effects"], "names": cfg["effect_names"],
                "extra": extra_choices(), "catalog_types": len(_catalog())}

    @app.get("/api/orion/effects")
    def effects():
        return state()

    @app.post("/api/orion/effects/experimental")
    def experimental(e: Experimental):
        cfg = settings()
        cfg["experimental_effects"] = e.enabled
        _save(cfg)
        return state()

    @app.post("/api/orion/effects/name")
    def name(n: EffectName):
        if not 1 <= n.type_id <= 255:
            raise HTTPException(status_code=400, detail="effect type out of range")
        cfg = settings()
        clean = n.name.strip()[:40]
        if clean:
            cfg["effect_names"][n.type_id] = clean
        else:
            cfg["effect_names"].pop(n.type_id, None)
        _save(cfg)
        return state()
