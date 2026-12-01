"""Safe input control: 12 preamps, 16 ADAT and 2 S/PDIF inputs.

Antelope-Ctl's web server takes raw single-channel writes (/api/gain, /api/mode,
...) and leaves the safety rules to the caller. Its CLI enforces them, so
this module does the same for the app, in one place, for both the real and
the mock backend:

* Refuse (never clamp) out-of-range channels, pairs and gains. An
  out-of-range index can hang the device (profile hazards).
* Gain must lie in the range for the channel's current input mode.
* Hi-Z only on the profile's hiz_channels (preamps 1-4).
* 48V is sent only while the channel is in mic mode, and it is turned off
  before the channel leaves mic mode.
* The device does not mirror anything across a linked pair. Like the
  Launcher, we write both channels. Linking pushes the lower channel's
  settings to the upper one.
* Input mode can't change on a linked pair (params.channel_link.
  mode_requires_unlink), so we unlink, set each channel, then re-link.

Every request becomes a list of primitive ops for a driver to run in order:
  ("param", <profile param name>, channel, raw value)
  ("link", "preamp" | "adat" | "spdif", pair, enabled)
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

BANKS = ("preamp", "adat", "spdif")


@dataclass(frozen=True)
class InputRules:
    n_preamp: int
    n_adat: int
    n_spdif: int
    modes: tuple[str, ...]              # allowed input modes, e.g. mic/line/hiz/direct
    mode_values: dict[str, int]         # mode name -> raw input_mode value
    mode_gain: dict[str, tuple[int, int]]
    hiz_channels: tuple[int, ...]
    adat_gain: tuple[int, int]
    spdif_gain: tuple[int, int]
    pairs: dict[str, int]               # link pairs per bank

    @classmethod
    def from_profile(cls, p: dict) -> "InputRules":
        params = p["params"]
        values = params["input_mode"]["values"]
        allowed = p.get("constraints", {}).get("input_mode_allowed_values")
        modes = tuple(values[str(k)].casefold() for k in sorted(int(k) for k in values)
                      if allowed is None or k in allowed or int(k) in allowed)
        gain = params["gain"]
        per_mode = gain.get("per_mode_range") or gain.get("range_by_mode") or {}
        fallback = tuple(gain.get("runtime_range", (-6, 75)))
        mode_gain = {m: tuple(per_mode.get(m, fallback)) for m in modes}
        ch = p["channels"]
        n_pre = int(ch.get("count_confirmed", ch.get("count", 12)))
        adat, spdif = p.get("adat", {}), p.get("spdif", {})
        return cls(
            n_preamp=n_pre,
            n_adat=int(adat.get("count", 16)),
            n_spdif=int(spdif.get("count", 2)),
            modes=modes,
            mode_values={values[k].casefold(): int(k) for k in values},
            mode_gain=mode_gain,
            hiz_channels=tuple(ch.get("hiz_channels", range(n_pre))),
            adat_gain=tuple(params.get("adat_gain", {}).get("range", (-6, 12))),
            spdif_gain=tuple(params.get("spdif_gain", {}).get("range", (-6, 12))),
            pairs={
                "preamp": int(ch.get("link_pairs", {}).get("count", n_pre // 2)),
                "adat": int(adat.get("link_pairs", {}).get("count", 0)),
                "spdif": int(spdif.get("link_pairs", {}).get("count", 0)),
            },
        )

    def describe(self) -> dict:
        return {
            "preamps": self.n_preamp, "adat": self.n_adat, "spdif": self.n_spdif,
            "modes": list(self.modes),
            "gain_ranges": {m: list(r) for m, r in self.mode_gain.items()},
            "hiz_channels": list(self.hiz_channels),
            "adat_gain": list(self.adat_gain), "spdif_gain": list(self.spdif_gain),
            "pairs": dict(self.pairs),
        }


def load_rules(profile_path) -> InputRules:
    with open(profile_path, encoding="utf-8") as f:
        return InputRules.from_profile(json.load(f))


class Refused(ValueError):
    """A request the device rules don't allow; nothing was sent."""


def _linked(links: dict | None, bank: str, ch: int) -> bool:
    flags = (links or {}).get(bank)
    return bool(flags) and ch // 2 < len(flags) and bool(flags[ch // 2])


def _check_ch(rules: InputRules, bank: str, ch: int):
    n = {"preamp": rules.n_preamp, "adat": rules.n_adat, "spdif": rules.n_spdif}[bank]
    if not 0 <= ch < n:
        raise Refused(f"{bank} channel {ch} out of range 0..{n - 1}")


def plan_preamp(rules: InputRules, channels: list[dict], links: dict | None, ch: int, *,
                mode: str | None = None, gain: int | None = None,
                phantom: bool | None = None, phase_invert: bool | None = None) -> list:
    """Ops for one preamp change; the linked partner follows. `channels` is the
    device's current state: [{ch, mode, gain, phantom, phase_invert}, ...]."""
    _check_ch(rules, "preamp", ch)
    if len(channels) < rules.n_preamp:
        raise Refused("preamp state not available yet")
    st = {c["ch"]: dict(c) for c in channels}    # simulated state as ops apply
    linked = _linked(links, "preamp", ch)
    targets = [ch, ch ^ 1] if linked else [ch]
    ops: list = []

    if mode is not None:
        mode = mode.casefold()
        if mode not in rules.modes:
            raise Refused(f"unknown input mode {mode!r}; one of {', '.join(rules.modes)}")
        for t in targets:
            if mode == "hiz" and t not in rules.hiz_channels:
                raise Refused(f"Hi-Z is only available on preamps "
                              f"{', '.join(str(c + 1) for c in rules.hiz_channels)}")
        changing = [t for t in targets if st[t]["mode"] != mode]
        if changing:
            if linked:
                ops.append(("link", "preamp", ch // 2, False))
            for t in changing:
                ops += _mode_ops(rules, st[t], t, mode)
            if linked:
                ops.append(("link", "preamp", ch // 2, True))

    if gain is not None:
        lo, hi = rules.mode_gain[st[ch]["mode"]]
        if not lo <= gain <= hi:
            raise Refused(f"gain {gain} dB outside {lo}..{hi} dB for {st[ch]['mode']} mode")
        for t in targets:
            if t == ch or st[t]["mode"] == st[ch]["mode"]:
                ops.append(("param", "gain", t, int(gain)))
                st[t]["gain"] = gain

    if phantom is not None:
        if st[ch]["mode"] != "mic":
            raise Refused("48V phantom power is only available in mic mode")
        for t in targets:
            if st[t]["mode"] == "mic":
                ops.append(("param", "phantom", t, int(phantom)))
                st[t]["phantom"] = phantom

    if phase_invert is not None:
        for t in targets:
            ops.append(("param", "phase_invert", t, int(phase_invert)))
            st[t]["phase_invert"] = phase_invert
    return ops


def _mode_ops(rules: InputRules, s: dict, t: int, mode: str) -> list:
    ops = []
    if s["mode"] == "mic" and mode != "mic" and s["phantom"]:
        ops.append(("param", "phantom", t, 0))
        s["phantom"] = False
    ops.append(("param", "input_mode", t, rules.mode_values[mode]))
    s["mode"] = mode
    lo, hi = rules.mode_gain[mode]
    if not lo <= s["gain"] <= hi:
        s["gain"] = max(lo, min(hi, s["gain"]))
        ops.append(("param", "gain", t, s["gain"]))
    return ops


def plan_link(rules: InputRules, channels: list[dict], gains: dict[str, list[dict]],
              bank: str, pair: int, enabled: bool) -> list:
    """Ops to link/unlink a pair. Linking makes the upper channel match the lower."""
    if bank not in BANKS:
        raise Refused(f"unknown input bank {bank!r}")
    n = rules.pairs[bank]
    if not 0 <= pair < n:
        raise Refused(f"{bank} pair {pair} out of range 0..{n - 1}")
    ops: list = [("link", bank, pair, enabled)]
    if not enabled:
        return ops
    lo_ch, hi_ch = pair * 2, pair * 2 + 1
    if bank == "preamp":
        if len(channels) < rules.n_preamp:
            return ops
        src, dst = dict(channels[lo_ch]), dict(channels[hi_ch])
        if src["mode"] != dst["mode"]:
            # set the mode before the link engages (mode_requires_unlink)
            ops[:0] = _mode_ops(rules, dst, hi_ch, src["mode"])
        if src["gain"] != dst["gain"]:
            ops.append(("param", "gain", hi_ch, src["gain"]))
        if src["mode"] == "mic" and src["phantom"] != dst["phantom"]:
            ops.append(("param", "phantom", hi_ch, int(src["phantom"])))
        if src["phase_invert"] != dst["phase_invert"]:
            ops.append(("param", "phase_invert", hi_ch, int(src["phase_invert"])))
    else:
        rows = gains.get(bank) or []
        if len(rows) > hi_ch and rows[lo_ch]["gain"] != rows[hi_ch]["gain"]:
            ops.append(("param", f"{bank}_gain", hi_ch, rows[lo_ch]["gain"]))
    return ops


def plan_digital_gain(rules: InputRules, links: dict | None, bank: str, ch: int,
                      gain: int) -> list:
    if bank not in ("adat", "spdif"):
        raise Refused(f"unknown digital input bank {bank!r}")
    _check_ch(rules, bank, ch)
    lo, hi = rules.adat_gain if bank == "adat" else rules.spdif_gain
    if not lo <= gain <= hi:
        raise Refused(f"{bank} gain {gain} dB outside {lo}..{hi} dB")
    targets = [ch, ch ^ 1] if _linked(links, bank, ch) else [ch]
    return [("param", f"{bank}_gain", t, int(gain)) for t in targets]


# ---- HTTP -----------------------------------------------------------------

class PreampChange(BaseModel):
    channel: int
    mode: str | None = None
    gain: int | None = None
    phantom: bool | None = None
    phase_invert: bool | None = None


class DigitalGain(BaseModel):
    bank: str
    channel: int
    gain: int


class LinkChange(BaseModel):
    bank: str
    pair: int
    enabled: bool


class InputDriver:
    """What a backend provides: current state, link flags and an op runner."""

    def channels(self) -> list[dict]: ...
    def digital(self) -> dict[str, list[dict]]: ...
    def links(self) -> dict | None: ...
    def execute(self, ops: list) -> None: ...


def mount(app: FastAPI, rules: InputRules, driver: InputDriver):
    """Register /api/orion/inputs* on either backend's app."""

    def run(build):
        try:
            ops = build()
        except Refused as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        driver.execute(ops)
        return {"ok": True, "ops": len(ops)}

    @app.get("/api/orion/inputs")
    def inputs():
        return {**rules.describe(), "links": driver.links()}

    @app.post("/api/orion/preamp")
    def preamp(c: PreampChange):
        return run(lambda: plan_preamp(
            rules, driver.channels(), driver.links(), c.channel, mode=c.mode,
            gain=c.gain, phantom=c.phantom, phase_invert=c.phase_invert))

    @app.post("/api/orion/digital-gain")
    def digital_gain(g: DigitalGain):
        return run(lambda: plan_digital_gain(rules, driver.links(), g.bank,
                                             g.channel, g.gain))

    @app.post("/api/orion/link")
    def link(l: LinkChange):
        return run(lambda: plan_link(rules, driver.channels(), driver.digital(),
                                     l.bank, l.pair, l.enabled))
