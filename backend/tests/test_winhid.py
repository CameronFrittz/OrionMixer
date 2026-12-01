"""Windows-only: Antelope-Ctl's HID transport must work on 64-bit Python once
orion_backend.winhid has patched it (no Orion needed)."""
import ctypes
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows HID API")


@pytest.fixture(scope="module")
def transport():
    from orion_backend import ensure_vendor_on_path
    from orion_backend.winhid import patch_transport

    ensure_vendor_on_path()
    assert patch_transport()
    from antelope import transport as t
    return t


def test_hid_scan_completes(transport):
    # Unpatched, the truncated HDEVINFO made this raise OSError (access violation).
    found = list(transport._iter_windows_hid())
    assert all(isinstance(path, str) and path for path, _, _ in found)


def test_transport_handle_io_roundtrip(transport):
    # NUL takes CreateFileW/WriteFile/ReadFile/CloseHandle exactly like a HID
    # collection would, so the handle signatures get exercised without a device.
    dev = transport.WindowsHidTransport("NUL", 8)
    try:
        assert dev.handle not in (None, -1)
        dev.write(bytes(8))
        assert dev._read_raw(0.05) is None  # NUL reads 0 bytes
    finally:
        dev.close()
    assert dev.handle is None


def test_patch_leaves_global_windll_alone(transport):
    assert transport.ctypes is not ctypes
    assert transport.ctypes.windll is not ctypes.windll
    assert ctypes.windll.kernel32.CreateFileW is not transport.ctypes.windll.kernel32.CreateFileW
