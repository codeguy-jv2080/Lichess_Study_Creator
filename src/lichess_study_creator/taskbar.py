"""Explicit Windows pinning properties, scoped to this process's own windows.

No shortcuts, taskbar pins, registry settings, or icon caches are edited here.
The shell reads these properties when the user chooses to pin the application.
"""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID


APP_ID = "LichessStudyCreator.Portable"
APP_NAME = "Lichess Study Creator"
COMMAND, ICON, DISPLAY_NAME, IDENTITY = 2, 3, 4, 5
# Identity goes last: Windows refreshes the taskbar when it is assigned.
PROPERTY_ORDER = (COMMAND, ICON, DISPLAY_NAME, IDENTITY)


def pinning_properties():
    executable = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False):
        arguments = [str(executable)]
    else:
        windowed_python = executable.with_name("pythonw.exe")
        arguments = [str(windowed_python if windowed_python.is_file() else executable),
                     "-m", "lichess_study_creator"]
    icon = Path(__file__).with_name("resources") / "app-icon.ico"
    return {COMMAND: subprocess.list2cmdline(arguments), ICON: f"{icon.resolve()},0",
            DISPLAY_NAME: APP_NAME, IDENTITY: APP_ID}


class _GUID(ctypes.Structure):
    _fields_ = [("data1", ctypes.c_uint32), ("data2", ctypes.c_uint16),
                ("data3", ctypes.c_uint16), ("data4", ctypes.c_ubyte * 8)]


class _PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", ctypes.c_uint32)]


class _CountedPointer(ctypes.Structure):
    _fields_ = [("count", ctypes.c_uint32), ("pointer", ctypes.c_void_p)]


class _Value(ctypes.Union):
    # The counted-pointer member supplies the native PROPVARIANT union size.
    _fields_ = [("text", ctypes.c_void_p), ("counted", _CountedPointer),
                ("integer", ctypes.c_uint64)]


class _PropVariant(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_uint16), ("reserved", ctypes.c_uint16 * 3),
                ("value", _Value)]


_FORMAT = _GUID.from_buffer_copy(UUID("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3").bytes_le)
_IID_STORE = _GUID.from_buffer_copy(UUID("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99").bytes_le)


def _check(result, operation):
    if result < 0:
        raise OSError(f"Windows taskbar {operation} failed (0x{result & 0xffffffff:08X}).")


@contextmanager
def _property_store(hwnd):
    if sys.platform != "win32":
        raise OSError("Windows taskbar properties are unavailable on this platform.")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    owner = user32.GetWindowThreadProcessId
    owner.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    owner.restype = wintypes.DWORD
    pid = wintypes.DWORD()
    if not owner(hwnd, ctypes.byref(pid)) or pid.value != os.getpid():
        raise OSError("Taskbar properties require a window owned by this application.")
    ole32 = ctypes.WinDLL("ole32")
    initialize = ole32.CoInitializeEx
    initialize.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    initialize.restype = ctypes.c_long
    initialized = initialize(None, 2)  # COINIT_APARTMENTTHREADED
    if initialized != -2147417850:  # RPC_E_CHANGED_MODE: COM already initialized.
        _check(initialized, "initialization")
    pointer = ctypes.c_void_p()
    release = None
    try:
        get_store = ctypes.WinDLL("shell32").SHGetPropertyStoreForWindow
        get_store.argtypes = [wintypes.HWND, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        get_store.restype = ctypes.c_long
        _check(get_store(hwnd, ctypes.byref(_IID_STORE), ctypes.byref(pointer)), "property access")
        table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        release = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(table[2])
        signature = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                      ctypes.POINTER(_PropertyKey), ctypes.POINTER(_PropVariant))
        yield pointer, signature(table[5]), signature(table[6]), ole32
    finally:
        if release is not None:
            release(pointer)
        if initialized >= 0:
            ole32.CoUninitialize()


def _set(store, property_id, text):
    pointer, _, set_value, _ = store
    key = _PropertyKey(_FORMAT, property_id)
    value = _PropVariant()  # VT_EMPTY removes a property.
    if text is not None:
        buffer = ctypes.create_unicode_buffer(text)
        value.vt = 31  # VT_LPWSTR
        value.value.text = ctypes.cast(buffer, ctypes.c_void_p).value
        # SetValue copies the string. This borrowed Python buffer is not freed by COM.
    _check(set_value(pointer, ctypes.byref(key), ctypes.byref(value)), "property update")


def set_window_properties(hwnd, properties):
    with _property_store(hwnd) as store:
        try:
            for property_id in PROPERTY_ORDER:
                _set(store, property_id, properties[property_id])
        except Exception:
            for property_id in reversed(PROPERTY_ORDER):
                try:
                    _set(store, property_id, None)
                except OSError:
                    pass
            raise


def clear_window_properties(hwnd):
    with _property_store(hwnd) as store:
        for property_id in reversed(PROPERTY_ORDER):
            _set(store, property_id, None)


def read_window_properties(hwnd):
    """Read back the native properties for hidden package verification."""
    values = {}
    with _property_store(hwnd) as (pointer, get_value, _, ole32):
        clear = ole32.PropVariantClear
        clear.argtypes = [ctypes.POINTER(_PropVariant)]
        clear.restype = ctypes.c_long
        for property_id in PROPERTY_ORDER:
            key = _PropertyKey(_FORMAT, property_id)
            value = _PropVariant()
            try:
                _check(get_value(pointer, ctypes.byref(key), ctypes.byref(value)), "property read")
                if value.vt == 31:
                    values[property_id] = ctypes.wstring_at(value.value.text)
                elif value.vt != 0:
                    raise OSError("Unexpected Windows taskbar property type.")
            finally:
                clear(ctypes.byref(value))
    return values


def verify_hidden_window():
    """Exercise the real Windows property store without displaying any window."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    create = user32.CreateWindowExW
    create.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
    create.restype = wintypes.HWND
    destroy = user32.DestroyWindow
    destroy.argtypes = [wintypes.HWND]
    destroy.restype = wintypes.BOOL
    visible = user32.IsWindowVisible
    visible.argtypes = [wintypes.HWND]
    visible.restype = wintypes.BOOL
    # The built-in STATIC class needs no registration; no WS_VISIBLE or ShowWindow.
    hwnd = create(0, "STATIC", "", 0, 0, 0, 1, 1, None, None, None, None)
    if not hwnd:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        assert not visible(hwnd)
        expected = pinning_properties()
        set_window_properties(hwnd, expected)
        assert read_window_properties(hwnd) == expected
        clear_window_properties(hwnd)
        assert read_window_properties(hwnd) == {}
        assert not visible(hwnd)
    finally:
        try:
            clear_window_properties(hwnd)
        finally:
            destroy(hwnd)
