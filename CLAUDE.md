# Orion Mixer

Desktop mixer for the Antelope Orion Studio Synergy Core (Windows first, macOS later),
replacing Antelope's Launcher. Owner: Cameron (Frittz).

## Layout
- `app/` — Tauri 2 shell (`src-tauri/`, Rust) + Svelte 5 UI (`src/`). The shell starts the
  backend as a child process and keeps its stdin open as a lifeline.
- `backend/orion_backend/` — Python. `real.py` wraps Antelope-Ctl's `webui/server.py`
  (all HID I/O, write queue, readback safety); `mock.py` is a simulated Orion with the same API.
  Our own safety layers sit on top and are shared by real + mock: `inputs.py` (preamp/ADAT/
  S/PDIF rules, link mirroring), `routing.py` (UA-style routing: one input per strip across all
  4 mixes, inserts on strip N = AFX channel N, output pair sources; real writes read fresh ->
  write -> read back). `winhid.py` fixes Antelope-Ctl's 64-bit Windows HID calls.
  `mock_afx.py` / `mock_routing.py` simulate the AFX rack and routing records.
  `routing.py` also does send-to-computer (DAW input N follows strip N, dry or with inserts).
  `console.py`: host-side solo, copy mix, clear solo/mutes, and shared reverb (Mix 1 as a
  reverb bus returned into Mix 2-4 on strips 31/32; its snapshot lives in ~/.orion-mixer).
  `sessions.py`: named sessions in ~/.orion-mixer/sessions (mixes, routing, preamps, links,
  reverb, app-side names). Recall never turns 48V on, skips output levels and rack effects,
  and saves "Before last recall" first. Strip/mix names and stereo pairs are app-side only
  (`app/src/lib/prefs.svelte.ts`); stereo pairs are mirrored by the UI, not the device link flag.
  `afx_ext.py`: EXPERIMENTAL switch (off by default, ~/.orion-mixer/settings.json) that widens
  Antelope-Ctl's five loadable effects to every catalog effect with an Orion type id plus
  effect types the owner names. Cameron chose this on 2026-12-01 as an explicit exception to
  the confirmed-writes rule below; it covers chain loads only, never parameters.
  `afx_params.py`: EXPERIMENTAL effect knobs behind the same switch (Cameron's call, 2026-12-01):
  reads an effect copy's parameter block with Antelope-Ctl's Memory Cat state query and writes
  it back whole, for layouts taken from Orion captures (30 effects) or sibling devices (36).
  Never run on hardware yet. Nothing is read until the user clicks; every write is read back,
  and a mismatch disables parameter writes until restart. No bypass, no ClearQ/Instinct.
  `afx_art.py` + `panels/<effect_id>.json`: real plugin faceplates. Antelope's artwork is read at
  runtime from the owner's own Antelope install (under C:/Users/Public/.AntelopeAudio) and is
  NEVER copied into this repo or the installer (Antelope's copyright); only our layout JSONs
  (positions, which control drives which parameter) are committed. Add an effect with
  `backend/tools/panel_preview.py`; previews go to a scratch dir, never the repo.
  Effect meters (found on the real unit 2026-12-02): the free-running 0x75 report holds, from
  byte 32, one [level, gain_reduction] pair per loaded effect in rack order (AFX channel, then
  slot, non-empty slots only); unused pairs are 96,96. Level is inverted dB-like; the GR unit is
  ASSUMED 0.25 dB/count (`app/src/lib/fxmeters.ts`), not calibrated. Only the first 16 pairs
  reach the UI (`meters_raw`), about twice a second. The effect state reply holds no meters.
  Routing is per mix (mixes can differ) and inserts use a compatible AFX channel, not N = N.
- Unverified on hardware: strip N <-> AFX In/Out N <-> rack channel N correspondence; that the
  Gazelle Reverb send is pre-fader (shared reverb depends on it); how many of the 32 computer
  record channels the Windows driver exposes (playback is 24).
- Native reverb on Mix 2-4 is NOT available: upstream marks those writes untested and Mix 2-4
  strips have no send. Don't write auraverb with mix != 0.
- `vendor/Antelope-Ctl/` — upstream protocol repo, pinned git submodule. Don't edit it here;
  its `PROTOCOL.md` and `profiles/orion_studio_sc.json` are the reference for every encoding.
- `scripts/Test-OrionConnection.ps1` — read-only hardware check for Windows.

## Commands
- Setup: `bash scripts/setup-dev.sh`
- Backend tests: `cd backend && .venv/bin/python -m pytest -q tests`
- UI check/build: `cd app && npm run check && npm run build`
- Rust: `cd app/src-tauri && cargo test`
- UI against the mock: `cd backend && .venv/bin/python -m orion_backend --mock` and
  `cd app && npm run dev` → http://localhost:1420

## Rules
- Cloud sessions have no Orion attached: verify against the mock, and say clearly that
  anything touching hardware still needs a test on Cameron's Windows machine.
- Never send device writes the profile doesn't mark `confirmed`; an out-of-range readback
  index can hang the device until a power cycle (see Antelope-Ctl PROTOCOL.md hazards).
- Encodings: mixer fader = dB attenuation 0..90 (0 = unity); pan −30..30; reverb send,
  bus level and meters are inverted 0..96 (0 = full, 96 = silent).
- On Windows, Antelope-Manager-Service locks the HID interface; only one controller at a time.
- License is GPL-3.0-or-later (inherited from Antelope-Ctl).
