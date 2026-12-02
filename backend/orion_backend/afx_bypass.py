"""Experimental: bypass / enable one AFX effect, or every effect on one AFX channel.

Wire format (Antelope-Ctl profiles/orion_studio_sc.json, frame.afx_slot.bypass):
a 320-byte report with [0] = 0x70, [4] = 0x14, [16] = 0x98, [17] = the effect's
copy number, [18] = its type, [19] = 1 for processing active, 0 for bypassed.
Upstream marks it capture-observed for 22 effect types (Memory Cat has the best
evidence) and has never sent it at runtime.

The current state comes from the same tagged state query afx_params uses
(reply byte 16: 1 = active, 0 = bypassed). Every write is checked: the state is
read before anything is sent (so a device that can't answer gets no write),
and read back afterwards; a state that doesn't read back as written disables
bypass writes until the app restarts. A linked AFX pair with the same effect in
the partner's same slot gets the change too, partner first, and both are
checked.

Behind afx_ext's experimental switch, like the effect settings. Nothing is read
until the user asks; nothing is polled.
"""
from __future__ import annotations

import threading
from typing import Protocol

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, StrictBool, StrictInt

from . import afx_ext, afx_params

N_CHANNELS, N_SLOTS = afx_params.N_CHANNELS, afx_params.N_SLOTS
MEMORY_CAT = afx_params.MEMORY_CAT

writes_disabled: str | None = None      # set after a failed readback; cleared by a restart


class Refused(ValueError):
    """The request is not allowed (HTTP 400)."""


class BypassDriver(Protocol):
    def read_active(self, type_id: int, instance: int) -> bool: ...
    def write_active(self, type_id: int, instance: int, active: bool) -> None: ...


def effect_name(type_id: int) -> str:
    if type_id == MEMORY_CAT:
        return "Memory Cat"
    layout = afx_params.layouts().get(type_id)
    if layout:
        return layout["name"]
    for spec in afx_ext._catalog().values():
        if spec["type_id"] == type_id:
            return spec["name"]
    return afx_ext.settings()["effect_names"].get(type_id, f"Effect {type_id}")


def _is_int(v) -> bool:
    return type(v) is int


class Bypass:
    def __init__(self, rack_state, driver: BypassDriver, lock: threading.Lock | None = None):
        self.rack_state, self.driver = rack_state, driver
        self.lock = lock or threading.Lock()     # shared with afx_params: one effect request at a time

    @staticmethod
    def _check_on():
        if not afx_ext.settings()["experimental_effects"]:
            raise Refused('Effect bypass is experimental. Turn on "Allow all effects" first.')

    def _chain(self, channel: int):
        if not (_is_int(channel) and 0 <= channel < N_CHANNELS):
            raise Refused("There is no such effect channel.")
        rack = self.rack_state() or {}
        chain = (rack.get("channels") or {}).get(str(channel))
        if not chain:
            raise Refused(f"AFX {channel + 1} hasn't been read from the Orion yet.")
        return rack, chain

    def _target(self, channel: int, slot: int):
        """-> (type id, instance, partner (channel, instance) or None)"""
        self._check_on()
        if not (_is_int(slot) and 0 <= slot < N_SLOTS):
            raise Refused("There is no such effect slot.")
        rack, chain = self._chain(channel)
        if slot >= len(chain):
            raise Refused(f"AFX {channel + 1} hasn't been read from the Orion yet.")
        type_id, instance = chain[slot]["type"], chain[slot]["instance"]
        if not type_id:
            raise Refused("That slot is empty.")
        if not (_is_int(type_id) and 1 <= type_id <= 255):
            raise Refused("The Orion reports an unexpected effect type in this slot.")
        if not (_is_int(instance) and 0 <= instance < afx_ext.MAX_INSTANCES):
            raise Refused("The Orion reports an unexpected copy number for this effect.")
        partner = None
        links = rack.get("links") or []
        if channel // 2 < len(links) and links[channel // 2] is True:
            other = (rack.get("channels") or {}).get(str(channel ^ 1))
            if other and slot < len(other) and other[slot]["type"] == type_id and other[slot]["instance"] != instance:
                partner = (channel ^ 1, other[slot]["instance"])
        return type_id, instance, partner

    def _read(self, type_id, instance) -> bool:
        got = self.driver.read_active(type_id, instance)
        if type(got) is not bool:
            raise RuntimeError("The Orion's answer about this effect didn't say whether it is bypassed.")
        return got

    @staticmethod
    def _view(channel, slot, type_id, instance, active, partner):
        return {"channel": channel, "slot": slot, "type_id": type_id, "instance": instance,
                "name": effect_name(type_id), "active": active, "mirrored": partner is not None,
                "partner_channel": partner[0] if partner else None}

    def get(self, channel: int, slot: int) -> dict:
        with self.lock:
            type_id, instance, partner = self._target(channel, slot)
            return self._view(channel, slot, type_id, instance, self._read(type_id, instance), partner)

    def _set(self, channel: int, slot: int, active: bool) -> dict:
        global writes_disabled
        type_id, instance, partner = self._target(channel, slot)
        if writes_disabled:
            raise RuntimeError(writes_disabled)
        targets = ([partner[1]] if partner else []) + [instance]        # partner first
        for inst in targets:                    # a device that can't answer gets no write
            self._read(type_id, inst)
        for inst in targets:
            self.driver.write_active(type_id, inst, active)
        for inst in targets:
            got = self._read(type_id, inst)
            if got != active:
                name = effect_name(type_id)
                writes_disabled = (
                    f"{name} didn't read back as {'active' if active else 'bypassed'} after the change "
                    f"(the Orion reports it {'active' if got else 'bypassed'}). Bypassing effects is switched off "
                    "until you restart Orion Mixer. Check the effect in Antelope's own software.")
                raise RuntimeError(writes_disabled)
        return self._view(channel, slot, type_id, instance, active, partner)

    def set(self, channel: int, slot: int, active: bool) -> dict:
        if type(active) is not bool:
            raise Refused("active must be true or false.")
        with self.lock:
            return self._set(channel, slot, active)

    def set_channel(self, channel: int, active: bool) -> dict:
        """Every effect on one AFX channel (and, slot by slot, its linked partner);
        stops at the first failure."""
        if type(active) is not bool:
            raise Refused("active must be true or false.")
        with self.lock:
            self._check_on()
            _rack, chain = self._chain(channel)
            slots = [s for s, e in enumerate(chain[:N_SLOTS]) if e.get("type")]
            if not slots:
                raise Refused(f"AFX {channel + 1} has no effects.")
            done = []
            for slot in slots:
                try:
                    done.append(self._set(channel, slot, active))
                except (Refused, RuntimeError) as e:
                    what = "Enabled" if active else "Bypassed"
                    raise type(e)(f"{what} {len(done)} of {len(slots)} effects on AFX {channel + 1}, then stopped "
                                  f"at slot {slot + 1}: {e}") from None
            return {"channel": channel, "active": active, "effects": done}


class BypassChange(BaseModel):
    channel: StrictInt
    slot: StrictInt
    active: StrictBool


class ChannelBypass(BaseModel):
    channel: StrictInt
    active: StrictBool


def mount(app: FastAPI, rack_state, driver: BypassDriver, lock: threading.Lock | None = None) -> Bypass:
    service = Bypass(rack_state, driver, lock)

    def guarded(fn, *args):
        try:
            return fn(*args)
        except Refused as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    @app.get("/api/orion/effect-bypass")
    def effect_bypass(channel: int, slot: int):
        return guarded(service.get, channel, slot)

    @app.post("/api/orion/effect-bypass")
    def set_effect_bypass(b: BypassChange):
        return guarded(service.set, b.channel, b.slot, b.active)

    @app.post("/api/orion/effect-bypass-channel")
    def set_channel_bypass(b: ChannelBypass):
        return guarded(service.set_channel, b.channel, b.active)

    return service
