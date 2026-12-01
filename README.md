# Orion Mixer

A modern desktop mixer for the **Antelope Orion Studio Synergy Core**, replacing
Antelope's Launcher/mixer. Windows first, macOS later. A Frittz project.

It is built on [Antelope-Ctl](https://github.com/diafebus/Antelope-Ctl), the
open-source, reverse-engineered control protocol for Antelope interfaces. That
repo is pinned as a git submodule in `vendor/Antelope-Ctl`, and its tested
device server does all hardware I/O.

```
┌──────────────── Orion Mixer (Tauri 2) ────────────────┐
│  app/src        Svelte UI  ── HTTP + SSE ──┐          │
│  app/src-tauri  Rust shell: starts/stops   │          │
│                 the backend, OS commands   ▼          │
│  backend/       orion_backend (Python) on 127.0.0.1:8714
│                 └─ vendor/Antelope-Ctl webui.server   │
└───────────────────────────────┬────────────────────────┘
                                │ HID (USB interface 3; audio untouched)
                          Orion Studio SC
```

## What works in v0.1

- Mixes 1–4: fader, pan, mute, solo for all 32 strips plus each mix's output
- Live strip meters for the mix you're viewing
- Gazelle Reverb (Mix 1): on/off, all 8 parameters, per-channel sends
- Monitor A/B and headphone 1/2: level, dim, mono, mute
- A simulated Orion (`--mock`) for working on the UI without hardware
- One-click "Release from Antelope" (stops Antelope's Windows service, which locks the device; Windows asks for approval)

## Important on Windows

Antelope's `Antelope-Manager-Service` holds the Orion's control interface
exclusively, so Orion Mixer and the Launcher can't control it at the same time.
Audio keeps working either way. To go back to Antelope's software, quit Orion
Mixer and run `Start-Service Antelope-Manager-Service` from an elevated PowerShell.

## First: check the connection

Before trusting the app with your unit, run the read-only check from an
elevated PowerShell (needs Python 3 and git):

```powershell
git clone --recurse-submodules https://github.com/CameronFrittz/OrionMixer
cd OrionMixer
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\Test-OrionConnection.ps1
```

It stops Antelope's service, reads identity/sample rate/preamps/outputs/mixes/
routing, restarts the service, and writes `scripts\orion-smoke-test.log`.

## Develop

Prerequisites: Python 3.11+, Node 22, Rust (stable), and on Windows the
WebView2 runtime (already on Windows 11).

```powershell
git submodule update --init --recursive

# backend
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q tests
cd ..

# app (dev mode runs backend\.venv's Python directly)
cd app
npm install
$env:ORION_BACKEND_MOCK = "1"   # simulated Orion; omit to use the real device
npm run tauri dev
```

UI-only work in a browser: run `python -m orion_backend --mock` in `backend/`
and `npm run dev` in `app/`, then open http://localhost:1420.

## Build an installer

```powershell
python backend\build_sidecar.py      # freezes the backend into app\src-tauri\binaries\
cd app
npx tauri build --bundles nsis
```

GitHub Actions does this on every push to `main` and attaches the Windows
installer to the run (`OrionMixer-windows-setup`).

## Roadmap

1. Real-device verification on Windows (connection test above)
2. Strip names from the routing matrix; routing view
3. Gazelle Reverb on Mixes 2–4 (the device keeps settings for each mix; verify it processes them)
4. AFX effects rack with the effects Antelope-Ctl can load today
5. Host-side effects engine: your own plugins/DSP returned into any mix
6. macOS: HID transport for Antelope-Ctl and a signed .app

## License

GPL-3.0-or-later, the same as Antelope-Ctl, which this app incorporates.
Not affiliated with or endorsed by Antelope Audio; "Antelope", "Orion" and
"Synergy Core" are their trademarks, used only to name the hardware.
