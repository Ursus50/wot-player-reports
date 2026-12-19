import ctypes as ct
from ctypes import wintypes
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time


class DataBlob(ct.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ct.POINTER(ct.c_ubyte))]


def dpapi(function, data):
    source = (ct.c_ubyte * len(data)).from_buffer_copy(data)
    payload = DataBlob(len(data), source)
    output = DataBlob()
    function.argtypes = [
        ct.POINTER(DataBlob), ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p,
        wintypes.DWORD, ct.POINTER(DataBlob),
    ]
    function.restype = wintypes.BOOL
    if not function(ct.byref(payload), None, None, None, None, 1, ct.byref(output)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(output.data, output.size)
    finally:
        local_free = ct.windll.kernel32.LocalFree
        local_free.argtypes = [ct.c_void_p]
        local_free.restype = ct.c_void_p
        local_free(output.data)


def unprotect_json(protected):
    return json.loads(dpapi(ct.WinDLL("crypt32", use_last_error=True).CryptUnprotectData, protected))


def protect_json(state):
    data = json.dumps(state, ensure_ascii=False).encode("utf-8")
    return dpapi(ct.WinDLL("crypt32", use_last_error=True).CryptProtectData, data)


def read_session(path):
    return unprotect_json(path.read_bytes())


def save_protected(path, state):
    # Stage only ciphertext. A failed write must leave the previous file intact.
    protected = protect_json(state)
    staged = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(staged.name)
    try:
        with staged:
            staged.write(protected)
        for attempt in range(3):
            try:
                os.replace(temporary, path)
                return
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(0.02)
    finally:
        temporary.unlink(missing_ok=True)


def save_session(path, state):
    path.with_suffix(".tmp").unlink(missing_ok=True)
    save_protected(path, state)


def forget_session(path):
    path.with_suffix(".tmp").unlink(missing_ok=True)
    path.unlink(missing_ok=True)
