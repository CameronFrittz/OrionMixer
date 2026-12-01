"""Entry point: python -m orion_backend [--mock] [--port N]

The desktop app launches this as a sidecar process. ORION_BACKEND_MOCK=1
selects mock mode too (handy from the Tauri dev shell).
"""
import argparse
import os
import sys
import threading

from . import DEFAULT_PORT, __version__


def _watch_lifeline():
    """Block on stdin; EOF means the app is gone (closed or crashed). Release the
    Orion's HID handle so Antelope's service or a new app instance can claim it."""
    try:
        while sys.stdin.buffer.read(1024):
            pass
    except (OSError, ValueError):
        pass
    server = sys.modules.get("webui.server")
    if server is not None:
        try:
            server.DEV.stop()
        except Exception:  # noqa: BLE001 -- exiting regardless
            pass
    os._exit(0)


def main():
    ap = argparse.ArgumentParser(prog="orion-backend")
    ap.add_argument("--mock", action="store_true",
                    help="simulate an Orion instead of opening the real device")
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("ORION_BACKEND_PORT", DEFAULT_PORT)))
    ap.add_argument("--lifeline", action="store_true",
                    help="exit when stdin closes (the desktop app holds it open)")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args()
    if args.lifeline:
        threading.Thread(target=_watch_lifeline, daemon=True).start()

    if args.mock or os.environ.get("ORION_BACKEND_MOCK") == "1":
        from . import mock
        print(f"[orion-backend] mock device on 127.0.0.1:{args.port}", flush=True)
        mock.run(args.port)
    else:
        from . import real
        print(f"[orion-backend] real device on 127.0.0.1:{args.port}", flush=True)
        real.run(args.port)


if __name__ == "__main__":
    main()
