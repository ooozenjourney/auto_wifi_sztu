from __future__ import annotations

import base64
import sys
from ctypes import POINTER, Structure, byref, c_byte, cast, create_string_buffer, string_at, wintypes
import ctypes
from typing import Tuple


CRYPTPROTECT_UI_FORBIDDEN = 0x1


class DATA_BLOB(Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", POINTER(c_byte))]


def _raise_last_error(prefix: str) -> None:
    err = ctypes.get_last_error()
    raise RuntimeError(f"{prefix} (winerr={err})")


def _blob_from_bytes(data: bytes) -> Tuple[DATA_BLOB, ctypes.Array]:
    # IMPORTANT: caller must keep the returned buffer alive for the duration of
    # any CryptProtectData/CryptUnprotectData call that uses the blob.
    buf = create_string_buffer(data)
    blob = DATA_BLOB(len(data), cast(buf, POINTER(c_byte)))
    return blob, buf


def _bytes_from_blob(blob: DATA_BLOB) -> bytes:
    if not blob.pbData or int(blob.cbData) <= 0:
        return b""
    return string_at(blob.pbData, blob.cbData)


def encrypt_text(plaintext: str) -> str:
    if not sys.platform.startswith("win"):
        raise RuntimeError("DPAPI is only available on Windows.")

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    CryptProtectData = crypt32.CryptProtectData
    CryptProtectData.argtypes = [
        POINTER(DATA_BLOB),
        wintypes.LPCWSTR,
        POINTER(DATA_BLOB),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        POINTER(DATA_BLOB),
    ]
    CryptProtectData.restype = wintypes.BOOL

    LocalFree = kernel32.LocalFree
    LocalFree.argtypes = [wintypes.HLOCAL]
    LocalFree.restype = wintypes.HLOCAL

    data_in = plaintext.encode("utf-8")
    blob_in, blob_in_buf = _blob_from_bytes(data_in)
    blob_out = DATA_BLOB()

    ok = CryptProtectData(byref(blob_in), "AutoWifi", None, None, None, CRYPTPROTECT_UI_FORBIDDEN, byref(blob_out))
    if not ok:
        _raise_last_error("CryptProtectData failed")
    try:
        encrypted = _bytes_from_blob(blob_out)
    finally:
        if blob_out.pbData:
            LocalFree(blob_out.pbData)

    return base64.b64encode(encrypted).decode("ascii")


def decrypt_text(cipher_b64: str) -> str:
    if not sys.platform.startswith("win"):
        raise RuntimeError("DPAPI is only available on Windows.")

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    CryptUnprotectData = crypt32.CryptUnprotectData
    CryptUnprotectData.argtypes = [
        POINTER(DATA_BLOB),
        POINTER(wintypes.LPWSTR),
        POINTER(DATA_BLOB),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        POINTER(DATA_BLOB),
    ]
    CryptUnprotectData.restype = wintypes.BOOL

    LocalFree = kernel32.LocalFree
    LocalFree.argtypes = [wintypes.HLOCAL]
    LocalFree.restype = wintypes.HLOCAL

    enc = base64.b64decode(cipher_b64.encode("ascii"))
    blob_in, blob_in_buf = _blob_from_bytes(enc)
    blob_out = DATA_BLOB()
    pdesc = wintypes.LPWSTR()

    ok = CryptUnprotectData(byref(blob_in), byref(pdesc), None, None, None, CRYPTPROTECT_UI_FORBIDDEN, byref(blob_out))
    if not ok:
        _raise_last_error("CryptUnprotectData failed")
    try:
        decrypted = _bytes_from_blob(blob_out)
    finally:
        if blob_out.pbData:
            LocalFree(blob_out.pbData)
        if pdesc:
            LocalFree(pdesc)

    return decrypted.decode("utf-8")
