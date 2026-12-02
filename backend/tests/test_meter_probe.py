"""Meter finder: recording phases and ranking bytes that separate them."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from orion_backend import meter_probe  # noqa: E402


def report(gr: int, noise: int) -> bytes:
    data = bytearray(320)
    data[0] = 0x73
    data[100] = gr          # the "gain reduction" byte
    data[101] = noise       # a byte that just wobbles
    return bytes(data)


def test_recorder_ranks_the_byte_that_follows_compression():
    rec = meter_probe.Recorder()
    rec.add("state_0x73", report(5, 1))            # ignored: not recording
    rec.start()
    rec.add("state_0x73", report(5, 1))            # ignored: no phase yet
    for phase, gr in [("light", 2), ("heavy", 40)]:
        rec.mark(phase)
        for i in range(10):
            rec.add("state_0x73", report(gr + i % 2, 20 + (i * 7) % 9))
    rec.stop()
    assert rec.status()["counts"] == {"light": {"state_0x73": 10}, "heavy": {"state_0x73": 10}}
    top = rec.analyze("light", "heavy")["reports"]["state_0x73"]["bytes"]
    assert top[0]["offset"] == 100 and top[0]["score"] > 10
    assert all(b["offset"] != 101 or b["score"] < top[0]["score"] for b in top)


def test_install_wraps_hooks_without_changing_results():
    seen = {}
    dev = SimpleNamespace(_parse_mixer_meters=lambda s: seen.setdefault("parsed", len(s)),
                          _read_meter=lambda *a, **k: b"\x75" + bytes(319))
    assert meter_probe.install(SimpleNamespace(DEV=dev))
    meter_probe.RECORDER.start()
    meter_probe.RECORDER.mark("p")
    assert dev._parse_mixer_meters(report(1, 1)) == 320
    assert dev._read_meter()[0] == 0x75
    assert meter_probe.RECORDER.status()["counts"]["p"] == {"state_0x73": 1, "meter_0x75": 1}
    meter_probe.RECORDER.stop()
    assert meter_probe.install(SimpleNamespace(DEV=dev))     # idempotent
