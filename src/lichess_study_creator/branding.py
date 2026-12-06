"""Shared application identity and packaged artwork."""
from pathlib import Path
import sys

from PySide6.QtGui import QIcon
from .taskbar import APP_ID, APP_NAME


def application_icon():
    return QIcon(str(Path(__file__).with_name("resources") / "app-icon.ico"))


def configure_application(app):
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Lichess Study Creator Portable")
    app.setWindowIcon(application_icon())
    if sys.platform == "win32":
        import ctypes
        # Keep taskbar identity stable across updates, including source launches.
        set_identity = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_identity.argtypes = [ctypes.c_wchar_p]
        set_identity.restype = ctypes.c_long
        set_identity(APP_ID)


def configure_window(window):
    from PySide6.QtWidgets import QApplication
    # An offscreen Qt window has no native HWND; package checks use their own hidden one.
    if sys.platform != "win32" or QApplication.platformName() != "windows":
        return
    from .taskbar import pinning_properties, set_window_properties
    hwnd = int(window.winId())
    try:
        set_window_properties(hwnd, pinning_properties())
        window.taskbar_hwnd = hwnd
    except OSError as exc:
        window.status.setText(f"Windows could not configure taskbar pinning. {exc}")


def clear_window(window):
    if window.taskbar_hwnd is not None:
        from .taskbar import clear_window_properties
        try:
            clear_window_properties(window.taskbar_hwnd)
        except OSError:
            pass  # A shell cleanup failure must not prevent closing the application.
        finally:
            window.taskbar_hwnd = None
