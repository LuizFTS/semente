"""Secrets on disk. On Windows only this user account, on this computer, can read them back."""

from __future__ import annotations

import base64
import sys

_DPAPI, _PLAIN = "dpapi:", "plain:"


def _crypt(name: str, data: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    call = getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)
    call.restype = wintypes.BOOL
    no_window = 0x1
    source = Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    if not call(ctypes.byref(source), None, None, None, None, no_window, ctypes.byref(out)):
        raise OSError(ctypes.get_last_error(), "o Windows recusou a operação")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.data, ctypes.c_void_p))


def protect(text: str) -> str:
    if sys.platform == "win32":
        return _DPAPI + base64.b64encode(_crypt("CryptProtectData", text.encode())).decode()
    return _PLAIN + base64.b64encode(text.encode()).decode()  # the folder is closed to other users


def reveal(stored: str) -> str:
    """The secret, or ``""`` when it can't be read here (another computer or user)."""
    try:
        if stored.startswith(_DPAPI):
            return _crypt("CryptUnprotectData", base64.b64decode(stored[len(_DPAPI) :])).decode()
        if stored.startswith(_PLAIN):
            return base64.b64decode(stored[len(_PLAIN) :]).decode()
    except (OSError, ValueError, AttributeError):
        pass
    return ""
