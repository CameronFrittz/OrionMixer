"""Simulated routing records for the mock backend, driven by routing.Router."""
import json
import threading

from fastapi import FastAPI

from . import ensure_vendor_on_path, routing, vendor_root


class MockRouting:
    def __init__(self, router: routing.Router):
        self.router, self.lock = router, threading.Lock()
        r, enc = router, router.encode
        strip_in = ([f"preamp:{n}" for n in range(1, 13)] + ["spdif:L", "spdif:R"]
                    + [f"compplay:{n}" for n in range(1, 17)] + ["mute", "mute"])
        mix = [enc(k) for k in strip_in]
        mix[0] = enc("afx:1")   # strip 1 runs through its inserts (Memory Cat in the mock rack)
        afx_in = [enc("mute")] * 32
        afx_in[0] = enc("preamp:1")
        self.records = {r.dest_id[d]: list(mix) for d in routing.MIX_DESTS}
        self.records[r.dest_id["afx_in"]] = afx_in
        stereo = lambda src, n: [enc(k) for k in r.stereo_pair(src)] * (n // 2)
        for name, src in [("monitor_a", "mix1"), ("monitor_b", "mix1"), ("headphone_1", "mix2"),
                          ("headphone_2", "mix3"), ("spdif_out", "mute"), ("adat_out", "mute"),
                          ("line_out", "mute"), ("reamp", "mute"), ("surround_in", "mute")]:
            dest = r.dest_id[name]
            self.records[dest] = stereo(src, r.channels[dest])
        self.records[r.dest_id["line_out"]][:2] = [enc("compplay:1"), enc("compplay:2")]
        com = r.dest_id["com_rec"]
        self.records[com] = [enc(f"preamp:{n}") for n in range(1, 13)] + [enc("mute")] * 20

    def records_copy(self):
        with self.lock:
            return {d: list(p) for d, p in self.records.items()}

    def write(self, router, plan):
        with self.lock:
            self.records.update(router.apply(self.records, plan))


class _Driver:
    def __init__(self, m: MockRouting):
        self.m = m

    def records(self):
        return self.m.records_copy()

    def write(self, router, plan):
        self.m.write(router, plan)


def mount(app: FastAPI):
    """Returns (router, driver) so console.py can share them."""
    ensure_vendor_on_path()
    profile = json.loads((vendor_root() / "profiles" / "orion_studio_sc.json").read_text(encoding="utf-8"))
    router = routing.Router(profile)
    m = MockRouting(router)
    driver = _Driver(m)
    routing.mount(app, router, driver)
    return router, driver
