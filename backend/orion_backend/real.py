"""Real-device mode: Antelope-Ctl's tested device server, plus what the desktop app needs.

We reuse webui/server.py unchanged (its device thread, write queue, readback
safety checks) and only add:
  * CORS so the Tauri webview origin may call it
  * GET /api/orion/health -- why the device is offline, in words the UI can show
"""
import os
import sys

from . import ALLOWED_ORIGINS, DEFAULT_PORT, __version__, ensure_vendor_on_path


def _offline_reason(profile) -> dict:
    """Explain an offline device. Only called while the worker has no handle."""
    from antelope import transport

    dev = profile.get("device", {})
    vid, pid = int(dev["vid"], 16), int(dev["pid"], 16)
    try:
        if sys.platform == "win32":
            transport.find_windows_hid(vid, pid)
        else:
            transport.find_hidraw(vid, pid)
    except PermissionError as e:
        return {"reason": "held_by_vendor_service", "detail": str(e)}
    except (FileNotFoundError, OSError) as e:
        return {"reason": "not_found", "detail": str(e)}
    return {"reason": "connecting", "detail": "Device found; connecting..."}


class _RealInputs:
    """inputs.InputDriver over Antelope-Ctl's device thread and write queue."""

    WRITE_GAP_S = 0.025   # profile min_write_interval_ms is 20
    LINK_SETTLE_S = 0.3   # the CLI's pause after SET_LINK

    def __init__(self, server):
        self.s = server

    def _snap(self):
        return self.s.DEV.get()[0]

    def channels(self):
        return self._snap().get("channels") or []

    def digital(self):
        snap = self._snap()
        return {"adat": snap.get("adat") or [], "spdif": snap.get("spdif") or []}

    def links(self):
        out = {}
        for layout in self.s.DEV.structured_readbacks_json().get("layouts", []):
            if layout.get("kind") != "link_table" or not layout.get("safe"):
                continue
            records = layout.get("current", {}).get(str(layout.get("index")))
            if records:
                out[layout["name"]] = [bool(r.get("linked")) for r in records]
        return out

    def execute(self, ops):
        import time
        from antelope import protocol as proto

        s, profile = self.s, self.s.PROFILE
        for op in ops:
            if op[0] == "param":
                _, name, ch, value = op
                pkt = proto.build_command(profile, name, ch, value)
                s._submit(lambda t, pkt=pkt: (t.write(pkt), time.sleep(self.WRITE_GAP_S)))
            else:
                _, bank, pair, enabled = op
                pkt = proto.build_link_command(
                    profile, pair, enabled, space=proto.input_link_space(profile, bank))
                s._queue_input_link_write(pkt, bank, pair)
                s._submit(lambda t: time.sleep(self.LINK_SETTLE_S))


def build_app():
    ensure_vendor_on_path()
    from .winhid import patch_transport
    patch_transport()  # must precede any device scan (see winhid.py)
    os.environ.setdefault("ANTELOPE_PROFILE", "orion_studio_sc.json")
    from fastapi.middleware.cors import CORSMiddleware
    from webui import server  # noqa: E402  (loads the profile on import)

    app = server.app
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    from . import inputs
    inputs.mount(app, inputs.InputRules.from_profile(server.PROFILE), _RealInputs(server))

    @app.get("/api/orion/health")
    def health():
        snap, _ = server.DEV.get()
        info = {
            "backend": "real",
            "version": __version__,
            "device": server.PROFILE.get("device", {}).get("name"),
            "online": bool(snap.get("online")),
            "reason": None,
            "detail": None,
        }
        if not info["online"]:
            info.update(_offline_reason(server.PROFILE))
        return info

    return server


def run(port: int = DEFAULT_PORT):
    os.environ["ANTELOPE_PORT"] = str(port)
    server = build_app()
    server.run_server()
