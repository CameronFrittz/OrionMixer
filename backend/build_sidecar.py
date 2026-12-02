"""Freeze the backend into one executable for the Tauri app to ship as a sidecar.

    python backend/build_sidecar.py

Writes app/src-tauri/binaries/orion-backend-<rust target triple>[.exe], the
name Tauri's `bundle.externalBin` expects. Run it on each OS you ship for
(Windows now, macOS later) -- PyInstaller does not cross-compile.
"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
VENDOR = ROOT / "vendor" / "Antelope-Ctl"
BIN_DIR = ROOT / "app" / "src-tauri" / "binaries"
SEP = os.pathsep  # PyInstaller --add-data separator


def target_triple() -> str:
    try:
        out = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
        return next(l.split(": ", 1)[1] for l in out.splitlines() if l.startswith("host: "))
    except (OSError, subprocess.CalledProcessError, StopIteration):
        machine = platform.machine().lower()
        arch = "aarch64" if machine in ("arm64", "aarch64") else "x86_64"
        return {"win32": f"{arch}-pc-windows-msvc", "darwin": f"{arch}-apple-darwin"}.get(
            sys.platform, f"{arch}-unknown-linux-gnu")


def main():
    if not (VENDOR / "antelope" / "protocol.py").exists():
        sys.exit("vendor/Antelope-Ctl missing: git submodule update --init --recursive")
    work = BACKEND / "build"
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
        "--name", "orion-backend",
        "--distpath", str(work / "dist"), "--workpath", str(work / "work"),
        "--specpath", str(work),
        "--paths", str(BACKEND), "--paths", str(VENDOR),
        # Antelope-Ctl is imported at runtime, so name it for analysis
        "--hidden-import", "webui.server", "--hidden-import", "webui.device_ui",
        "--hidden-import", "webui.afx_catalog", "--hidden-import", "webui.afx_test",
        "--collect-submodules", "orion_backend", "--collect-submodules", "antelope", "--collect-submodules", "uvicorn",
        # data files server.py / catalog.py locate relative to their own __file__
        "--add-data", f"{VENDOR / 'profiles'}{SEP}profiles",
        "--add-data", f"{VENDOR / 'webui' / 'static'}{SEP}webui/static",
        "--add-data", f"{VENDOR / 'webui' / 'assets'}{SEP}webui/assets",
        # our effect panel layouts (afx_art.panels_dir)
        "--add-data", f"{BACKEND / 'orion_backend' / 'panels'}{SEP}orion_backend/panels",
        str(BACKEND / "entry.py"),
    ]
    subprocess.run(cmd, check=True)

    exe = "orion-backend.exe" if sys.platform == "win32" else "orion-backend"
    suffix = ".exe" if sys.platform == "win32" else ""
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    dest = BIN_DIR / f"orion-backend-{target_triple()}{suffix}"
    shutil.copy2(work / "dist" / exe, dest)
    print(f"sidecar -> {dest}")


if __name__ == "__main__":
    main()
