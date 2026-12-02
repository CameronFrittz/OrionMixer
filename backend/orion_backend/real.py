"""Real-device mode: Antelope-Ctl's tested device server, plus what the desktop app needs.

We reuse webui/server.py unchanged (its device thread, write queue, readback
safety checks) and only add:
  * CORS so the Tauri webview origin may call it
  * GET /api/orion/health -- why the device is offline, in words the UI can show
"""
import os
import time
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


class _RealRouting:
    """routing.RoutingDriver: fresh read -> write whole group -> read back.

    Antelope-Ctl's /api/route writes from its cache and only re-reads on the
    45 s sweep; here every write is checked against the device before the
    request returns, like its CLI `route` command.
    """

    CAT = 0x03

    def __init__(self, server):
        self.s = server

    def records(self):
        with self.s.DEV._lock:
            return {int(d): [tuple(p) for p in pairs] for d, pairs in self.s.DEV.routing.items()}

    def _read(self, transport, dest):
        from antelope import protocol as proto

        profile = self.s.PROFILE
        data = transport.query(
            proto.build_readback_query(profile, self.CAT, dest),
            lambda x: proto.is_readback_response(profile, x, self.CAT, dest), timeout=1.5)
        if data is None:
            raise RuntimeError(f"No routing readback from the Orion for group {dest}; nothing was changed")
        _dest, pairs = proto.parse_routing_record(profile, proto.readback_body(profile, data))
        return [tuple(p) for p in pairs]

    def write(self, router, plan):
        import time
        from concurrent.futures import Future
        from antelope import protocol as proto

        dev, profile = self.s.DEV, self.s.PROFILE
        done = Future()

        def job(transport):
            if not done.set_running_or_notify_cancel():
                return
            try:
                fresh = {dest: self._read(transport, dest) for dest in plan}
                new = router.apply(fresh, plan)
                for dest, pairs in new.items():
                    transport.write(proto.build_route_command(profile, dest, pairs))
                    time.sleep(0.025)
                time.sleep(0.1)
                for dest, pairs in new.items():
                    got = self._read(transport, dest)
                    dev._cache_routing(dest, got)
                    if got != pairs:
                        raise RuntimeError("The Orion's routing didn't read back as written; "
                                           "check the routing before continuing")
            except Exception as e:  # noqa: BLE001 -- reported to the caller
                done.set_exception(e)
                if isinstance(e, OSError):
                    raise
            else:
                done.set_result(True)

        if dev.submit(job, on_discard=done.cancel) is False:
            raise RuntimeError("The Orion is offline")
        try:
            done.result(timeout=10)
        except TimeoutError:
            raise RuntimeError("Routing change timed out; refresh before trying again") from None


class _RealMixer:
    """console.MixerDriver: Antelope-Ctl's own /api/mix and /api/mix-solo
    handlers, called in-process so their validation and write queue apply."""

    def __init__(self, server):
        self.s = server

    def current(self):
        return {int(m): slots for m, slots in self.s.DEV.mixer_json().items()}

    @staticmethod
    def _check(resp):
        if not isinstance(resp, dict):   # the handlers return a JSONResponse on refusal
            import json
            raise RuntimeError(json.loads(resp.body).get("error", "the Orion refused the change"))

    def write(self, m, ch, **fields):
        self._check(self.s.api_mix(self.s.MixStrip(mix=m, channel=ch, **fields)))

    def solo(self, m, ch, on):
        self._check(self.s.api_mix_solo(self.s.MixSolo(mix=m, channel=ch, on=on)))


class _RealReverb:
    """sessions.ReverbDriver: Mix 1's Gazelle Reverb through Antelope-Ctl's handler."""

    def __init__(self, server):
        self.s = server

    def current(self):
        records = self.s.DEV.auraverb_json()
        return records[0] if records else None

    def set(self, **change):
        change = {k: v for k, v in change.items() if v is not None}
        _RealMixer._check(self.s.api_auraverb_change(self.s.AuraVerbChange(mix=0, **change)))


class _RealParams:
    """afx_params.ParamDriver: one effect copy's parameter block, on the device worker.

    EXPERIMENTAL, never run on hardware. The frames are the ones Antelope-Ctl
    captured for Memory Cat (antelope/afx.py), with another effect type and
    block length. The state reply does not echo the copy number, so after a
    missing or odd reply no further state query is sent on that connection.

    Also afx_bypass.BypassDriver: the same state query for the processing flag
    only (any effect type; Memory Cat copies 0-2, the ones upstream captured),
    and the capture-observed 0x14/0x98 bypass frame.
    """

    REPLY_PREFIX = bytes.fromhex("750000004001000007000000")

    def __init__(self, server):
        self.s = server
        self.failed_transport = None
        self.last_replies = {}    # (type, copy) -> (time, full 320-byte state reply)

    def _on_worker(self, fn, what):
        from concurrent.futures import Future

        done = Future()

        def job(transport):
            if not done.set_running_or_notify_cancel():
                return
            try:
                result = fn(transport)
            except Exception as e:  # noqa: BLE001 -- reported to the caller
                done.set_exception(e)
                if isinstance(e, OSError):
                    raise
            else:
                done.set_result(result)

        if self.s.DEV.submit(job, on_discard=done.cancel) is False:
            raise RuntimeError("The Orion is offline")
        try:
            return done.result(timeout=10)
        except TimeoutError:
            raise RuntimeError(f"{what} timed out; nothing is known about the effect's settings") from None
        except OSError as e:
            raise RuntimeError(f"{what} failed: {e}") from None
        except Exception as e:  # noqa: BLE001 -- a cancelled job, or anything the worker raised
            if isinstance(e, RuntimeError):
                raise
            raise RuntimeError(f"{what} failed: {e or type(e).__name__}") from None

    @staticmethod
    def _check(type_id, instance, n):
        if not (type(type_id) is int and 1 <= type_id <= 255 and type_id != 73
                and type(instance) is int and 0 <= instance <= 15 and type(n) is int and 1 <= n <= 64):
            raise RuntimeError("That effect is outside what Orion Mixer will ask the Orion about")

    @staticmethod
    def _check_state(type_id, instance):
        """Bypass state: any effect type, Memory Cat only for the copies upstream captured (0-2)."""
        if not (type(type_id) is int and 1 <= type_id <= 255 and type(instance) is int
                and (0 <= instance <= 2 if type_id == 73 else 0 <= instance <= 15)):
            raise RuntimeError("That effect is outside what Orion Mixer will ask the Orion about")

    def _query(self, type_id, instance, n):
        """The tagged state query: {"active", "block": n parameter bytes (n may be 0)}."""
        request = bytearray(320)
        request[0], request[4], request[8] = 0x74, 0x11, 0x07
        request[12:16] = (0x80000000 | type_id).to_bytes(4, "little")
        request[16:20] = instance.to_bytes(4, "little")
        expected = self.REPLY_PREFIX + bytes(request[12:16])

        def fail(transport):
            self.failed_transport = transport
            if type_id == 73:   # a late Memory Cat reply must not reach upstream's own Memory Cat reads
                self.s.AFX_TEST.parameter_query_failed_transport = transport

        def job(transport):
            if transport is self.failed_transport or \
                    transport is getattr(self.s.AFX_TEST, "parameter_query_failed_transport", None):
                raise RuntimeError("An earlier settings request got no clean answer. Reconnect the Orion "
                                   "(or restart Orion Mixer) before reading effect settings again.")
            data = transport.query(bytes(request), lambda d: d is not None and len(d) == 320
                                   and bytes(d[:16]) == expected, timeout=1.5, retries=0)
            if data is None:
                fail(transport)
                raise RuntimeError("The Orion didn't answer the settings request for this effect. "
                                   "Nothing was changed. Reconnect the Orion before trying again.")
            if data[16] not in (0, 1):
                fail(transport)
                raise RuntimeError("The Orion's answer about this effect didn't look right. "
                                   "Nothing was changed. Reconnect the Orion before trying again.")
            # keep the whole answer: bytes after the parameter block may carry the
            # effect's meters (meter finder, 2026-12-02); diagnostic only
            self.last_replies[(type_id, instance)] = (time.time(), bytes(data))
            return {"active": bool(data[16]), "block": bytes(data[17:17 + n])}

        return self._on_worker(job, "Reading the effect's state")

    def read(self, type_id, instance, n):
        self._check(type_id, instance, n)
        return self._query(type_id, instance, n)

    def read_active(self, type_id, instance):
        """afx_bypass.BypassDriver: only the processing flag (reply byte 16)."""
        self._check_state(type_id, instance)
        return self._query(type_id, instance, 0)["active"]

    def write_active(self, type_id, instance, active):
        """frame.afx_slot.bypass: [16] 0x98, [17] copy, [18] type, [19] 1 = active / 0 = bypassed.
        Capture-observed upstream, never sent at runtime there: experimental."""
        import time

        self._check_state(type_id, instance)
        if type(active) is not bool:
            raise RuntimeError("active must be true or false")
        packet = bytearray(320)
        packet[0], packet[4] = 0x70, 0x14
        packet[16:20] = bytes([0x98, instance, type_id, 1 if active else 0])

        def job(transport):
            transport.write(bytes(packet))
            time.sleep(0.05)    # profile min_write_interval_ms is 20; settle before the readback

        self._on_worker(job, "Bypassing the effect")

    def write(self, type_id, instance, block):
        import time

        block = bytes(block)
        self._check(type_id, instance, len(block))
        packet = bytearray(320)
        packet[0], packet[4] = 0x70, 0x12 + 2 + len(block)
        packet[16:20] = bytes([0xD5, 2 + len(block), type_id, instance])
        packet[20:20 + len(block)] = block

        def job(transport):
            transport.write(bytes(packet))
            time.sleep(0.05)    # profile min_write_interval_ms is 20; settle before the readback

        self._on_worker(job, "Changing the effect's settings")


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

    from . import afx_ext, inputs
    afx_ext.mount(app)   # experimental effect loading, off unless switched on
    from . import afx_params   # experimental effect settings, behind the same switch
    param_driver = _RealParams(server)
    params = afx_params.mount(app, server.AFX_TEST.state, param_driver)
    from . import afx_bypass   # experimental effect bypass, same switch, same driver and lock
    afx_bypass.mount(app, server.AFX_TEST.state, param_driver, params.lock)
    from . import afx_art      # effect faceplates: read-only, no device I/O
    afx_art.mount(app)
    from . import meter_probe   # read-only: records full device reports for the meter finder
    meter_probe.mount(app, meter_probe.install(server))
    meter_probe.mount_state_replies(app, server.AFX_TEST.state, param_driver)
    rules, input_driver = inputs.InputRules.from_profile(server.PROFILE), _RealInputs(server)
    inputs.mount(app, rules, input_driver)
    from . import routing
    router, routes = routing.Router(server.PROFILE), _RealRouting(server)
    routing.mount(app, router, routes)
    from . import console
    desk = console.Console(_RealMixer(server), router, routes)
    console.mount(app, desk)
    from . import sessions
    sessions.mount(app, sessions.Sessions(desk, rules, input_driver, _RealReverb(server)))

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
