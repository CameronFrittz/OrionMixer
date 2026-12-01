"""64-bit-safe Windows API signatures for Antelope-Ctl's HID transport.

Antelope-Ctl's antelope/transport.py calls setupapi/hid/kernel32 through
ctypes.windll without declaring argtypes/restype. ctypes then treats every
return value as a 32-bit int, so on 64-bit Python the HDEVINFO from
SetupDiGetClassDevsW (a heap pointer) is truncated. The truncated handle is passed
back into SetupDiEnumDeviceInterfaces and crashes with an access violation, which
ctypes turns into OSError. The scan then finds no HID devices, so the Orion looks
unplugged.

We don't edit the vendored submodule. patch_transport() instead gives that
module its own ctypes view whose `windll` loads private DLL objects with
correct signatures. Other code in the process (which shares ctypes.windll's
cached function objects) is unaffected.
"""
import ctypes
import sys
import types

_patched = False


def _signed_libs():
    from ctypes import wintypes as W

    loader = ctypes.LibraryLoader(ctypes.WinDLL)
    setup, hid, k32 = loader.setupapi, loader.hid, loader.kernel32
    P = ctypes.c_void_p
    # File handles come back as c_ssize_t so INVALID_HANDLE_VALUE stays -1,
    # which is what transport.py compares against.
    H = ctypes.c_ssize_t

    hid.HidD_GetHidGuid.argtypes = [P]
    hid.HidD_GetHidGuid.restype = None
    hid.HidD_GetAttributes.argtypes = [H, P]
    hid.HidD_GetAttributes.restype = W.BOOLEAN

    setup.SetupDiGetClassDevsW.argtypes = [P, W.LPCWSTR, W.HWND, W.DWORD]
    setup.SetupDiGetClassDevsW.restype = W.HANDLE
    setup.SetupDiEnumDeviceInterfaces.argtypes = [W.HANDLE, P, P, W.DWORD, P]
    setup.SetupDiEnumDeviceInterfaces.restype = W.BOOL
    setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [W.HANDLE, P, P, W.DWORD, P, P]
    setup.SetupDiGetDeviceInterfaceDetailW.restype = W.BOOL
    setup.SetupDiDestroyDeviceInfoList.argtypes = [W.HANDLE]
    setup.SetupDiDestroyDeviceInfoList.restype = W.BOOL

    k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, P, W.DWORD, W.DWORD, W.HANDLE]
    k32.CreateFileW.restype = H
    k32.ReadFile.argtypes = [H, P, W.DWORD, P, P]
    k32.ReadFile.restype = W.BOOL
    k32.WriteFile.argtypes = [H, P, W.DWORD, P, P]
    k32.WriteFile.restype = W.BOOL
    k32.CloseHandle.argtypes = [H]
    k32.CloseHandle.restype = W.BOOL
    k32.GetLastError.argtypes = []
    k32.GetLastError.restype = W.DWORD
    return loader


def patch_transport() -> bool:
    """Give antelope.transport 64-bit-safe Windows calls. No-op off Windows.

    Needs Antelope-Ctl on sys.path (ensure_vendor_on_path) first. Returns True
    if the patch is in place.
    """
    global _patched
    if sys.platform != "win32":
        return False
    if _patched:
        return True
    from antelope import transport

    view = types.ModuleType("ctypes_for_antelope_transport")
    view.__dict__.update(ctypes.__dict__)
    view.windll = _signed_libs()
    transport.ctypes = view
    _patched = True
    return True
