"""OrionMixer backend: serves the device API the desktop app talks to.

Two modes share one HTTP API (the one defined by Antelope-Ctl's webui/server.py):

* real -- runs Antelope-Ctl's device server against the Orion over HID
* mock -- a simulated Orion for UI work without hardware (or on a Mac today)
"""
import os
import sys
from pathlib import Path

__version__ = "0.1.0"

DEFAULT_PORT = 8714

# Origins the Tauri webview (and the Vite dev server) load the UI from.
ALLOWED_ORIGINS = [
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "http://localhost:1420",
    "http://127.0.0.1:1420",
]


def vendor_root() -> Path:
    """Locate the Antelope-Ctl checkout (submodule in dev, bundled when frozen)."""
    env = os.environ.get("ORION_ANTELOPE_CTL")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):  # PyInstaller bundle: modules + data at _MEIPASS
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parents[2] / "vendor" / "Antelope-Ctl"


def ensure_vendor_on_path() -> Path:
    root = vendor_root()
    if getattr(sys, "frozen", False):
        return root  # antelope/webui were frozen into the bundle by build_sidecar.py
    if not (root / "antelope" / "protocol.py").exists():
        raise SystemExit(
            f"Antelope-Ctl not found at {root}.\n"
            "Run: git submodule update --init --recursive")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    return root
