"""Locale-independent Windows process enumeration and safe subprocess output helpers."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import locale
import os
from typing import Iterable, Sequence

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
ERROR_NO_MORE_FILES = 18
MAX_PATH = 260


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * MAX_PATH),
    ]


class ProcessEnumerationError(RuntimeError):
    """Raised when the host OS refuses or fails to enumerate running processes."""


def decode_process_bytes(data: bytes | str | None, preferred_encodings: Sequence[str] = ()) -> str:
    """Safely decode subprocess output without ever raising UnicodeDecodeError or AttributeError."""
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    encodings: list[str] = list(preferred_encodings)
    for candidate in ("utf-8", locale.getpreferredencoding(False)):
        if candidate and candidate.lower() not in {e.lower() for e in encodings}:
            encodings.append(candidate)
    if os.name == "nt":
        for cp in ("oem", "mbcs", "cp1252"):
            if cp not in {e.lower() for e in encodings}:
                encodings.append(cp)
    for enc in encodings:
        try:
            return data.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", errors="replace")


def safe_splitlines(output: bytes | str | None, preferred_encodings: Sequence[str] = ()) -> list[str]:
    """Convert subprocess output (str, bytes, or None) to lines safely."""
    return decode_process_bytes(output, preferred_encodings).splitlines()


def _load_kernel32():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def enumerate_windows_process_names(kernel32=None) -> list[str]:
    """Enumerate running Windows process executable names via native Unicode Toolhelp32 API."""
    if os.name != "nt" and kernel32 is None:
        return []
    k32 = kernel32 if kernel32 is not None else _load_kernel32()
    ctypes.set_last_error(0)
    snapshot = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot is None or snapshot == INVALID_HANDLE_VALUE:
        err = ctypes.get_last_error()
        raise ProcessEnumerationError(
            f"Windows process enumeration failed (CreateToolhelp32Snapshot error {err}). "
            "Installation was safely blocked because Ouroboros cannot verify whether xc3.exe is running."
        )
    names: list[str] = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ctypes.set_last_error(0)
        ok = k32.Process32FirstW(snapshot, ctypes.byref(entry))
        if not ok:
            err = ctypes.get_last_error()
            raise ProcessEnumerationError(
                f"Windows process enumeration failed (Process32FirstW error {err}). "
                "Installation was safely blocked because Ouroboros cannot verify whether xc3.exe is running."
            )
        while True:
            exe_name = entry.szExeFile
            if exe_name:
                names.append(exe_name)
            ctypes.set_last_error(0)
            has_next = k32.Process32NextW(snapshot, ctypes.byref(entry))
            if not has_next:
                err = ctypes.get_last_error()
                if err not in (0, ERROR_NO_MORE_FILES):
                    raise ProcessEnumerationError(
                        f"Windows process enumeration was interrupted (Process32NextW error {err}). "
                        "Installation was safely blocked because Ouroboros cannot verify whether xc3.exe is running."
                    )
                break
    finally:
        k32.CloseHandle(snapshot)
    return names


def is_process_running(target_name: str, process_names: Iterable[str] | None = None, kernel32=None) -> bool:
    """Case-insensitive exact executable-name match (Unicode-safe, locale-independent)."""
    wanted = target_name.strip().casefold()
    if not wanted:
        raise ValueError("Process name to check must not be empty.")
    names = enumerate_windows_process_names(kernel32=kernel32) if process_names is None else process_names
    return any(str(name).casefold() == wanted for name in names)
