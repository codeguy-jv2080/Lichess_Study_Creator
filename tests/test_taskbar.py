"""Real shell-property round trip and relaunch arguments, without desktop control."""
import ctypes
from pathlib import Path
import sys

import pytest

from lichess_study_creator import taskbar


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shell integration")
def test_native_pinning_properties_round_trip_and_cleanup():
    assert ctypes.sizeof(taskbar._PropertyKey) == 20
    assert ctypes.sizeof(taskbar._PropVariant) == (24 if ctypes.sizeof(ctypes.c_void_p) == 8 else 16)
    taskbar.verify_hidden_window()


def test_packaged_pin_uses_current_exe_without_self_test_arguments(tmp_path, monkeypatch):
    executable = tmp_path / "Chess Apps" / "Lichess Study Creator.exe"
    monkeypatch.setattr(sys, "executable", str(executable))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", [str(executable), "--self-test", "report.json"])
    properties = taskbar.pinning_properties()
    assert properties[taskbar.COMMAND] == f'"{executable.resolve()}"'
    assert properties[taskbar.IDENTITY] == "LichessStudyCreator.Portable"
    assert properties[taskbar.DISPLAY_NAME] == "Lichess Study Creator"
    assert properties[taskbar.ICON].endswith("app-icon.ico,0")
    assert Path(properties[taskbar.ICON][:-2]).is_file()


def test_source_pin_uses_existing_windowed_python_and_module(tmp_path, monkeypatch):
    python = tmp_path / "Dev Environment" / "python.exe"
    python.parent.mkdir()
    windowed = python.with_name("pythonw.exe")
    windowed.touch()
    monkeypatch.setattr(sys, "executable", str(python))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert taskbar.pinning_properties()[taskbar.COMMAND] == f'"{windowed.resolve()}" -m lichess_study_creator'


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shell integration")
def test_invalid_window_cannot_receive_properties():
    with pytest.raises(OSError, match="owned by this application"):
        taskbar.set_window_properties(0, taskbar.pinning_properties())
