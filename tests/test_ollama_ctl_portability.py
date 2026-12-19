"""The local model tool must not assume Windows: executable name, process detachment and stopping depend on the platform.
Stopping must never touch an Ollama process outside this project's .local/ollama folder."""
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ollama_ctl  # noqa: E402


def test_executable_has_the_exe_suffix_only_on_windows():
    assert ollama_ctl.exe_path("win32").name == "ollama.exe"
    assert ollama_ctl.exe_path("darwin").name == "ollama"
    assert ollama_ctl.exe_path("linux").parent == ollama_ctl.ROOT / ".local" / "ollama"


def test_server_is_detached_with_windows_flags_or_a_new_posix_session():
    # CREATE_NEW_PROCESS_GROUP (0x200) | CREATE_NO_WINDOW (0x08000000). DETACHED_PROCESS must not be added: Windows ignores CREATE_NO_WINDOW
    # in that combination and the server's console children then open visible windows.
    assert ollama_ctl.detach_kwargs("win32") == {"creationflags": 0x200 | 0x08000000}
    assert ollama_ctl.detach_kwargs("darwin") == {"start_new_session": True}


def test_posix_stop_ignores_a_missing_pid_file(tmp_path):
    assert ollama_ctl.stop_posix(tmp_path / "missing.pid") == "not running"


def test_windows_stop_only_targets_processes_under_the_project_folder(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(ollama_ctl.sys, "platform", "win32")
    kwargs = []
    monkeypatch.setattr(ollama_ctl.subprocess, "run", lambda cmd, **kw: (calls.append(cmd), kwargs.append(kw)))
    ollama_ctl.stop()
    (cmd,) = calls
    assert kwargs[0].get("creationflags") == 0x08000000      # the PowerShell helper must not open a window of its own
    assert cmd[0] == "powershell" and f"$_.Path -like '{ollama_ctl.OLLAMA_DIR}*'" in cmd[-1]
    assert "Stop-Process" in cmd[-1] and "only processes under" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform == "win32", reason="stop_posix is never used on Windows (stop() uses PowerShell); there os.kill(pid, 0) is TerminateProcess, not a liveness probe")
def test_posix_stop_ignores_a_stale_pid_file(tmp_path):
    stale = tmp_path / "stale.pid"
    stale.write_text("999999999")
    assert ollama_ctl.stop_posix(stale) == "not running"
    assert not stale.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX process group (killpg, a real `sleep` child); Windows stops the server with PowerShell instead, covered by test_windows_stop_only_targets_processes_under_the_project_folder")
def test_posix_stop_refuses_a_process_that_is_not_the_project_ollama(tmp_path):
    other = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        pid_file = tmp_path / "ollama.pid"
        pid_file.write_text(str(other.pid))
        assert ollama_ctl.stop_posix(pid_file).startswith("refused")
        assert other.poll() is None  # still running
    finally:
        os.kill(other.pid, signal.SIGKILL)
        other.wait()


@pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX process group (killpg, a real `sleep` child); Windows stops the server with PowerShell instead, covered by test_windows_stop_only_targets_processes_under_the_project_folder")
def test_posix_stop_terminates_the_project_process_group(tmp_path, monkeypatch):
    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    monkeypatch.setattr(ollama_ctl, "owned", lambda pid: pid == proc.pid)
    monkeypatch.setattr(ollama_ctl.time, "sleep", lambda s: None)  # the test's own child stays a zombie until reaped below
    pid_file = tmp_path / "ollama.pid"
    pid_file.write_text(str(proc.pid))
    assert ollama_ctl.stop_posix(pid_file) == f"stopped pid {proc.pid}"
    assert proc.wait(timeout=10) is not None
    assert not pid_file.exists()


def test_posix_stop_treats_a_corrupt_pid_file_as_not_running(tmp_path):
    bad = tmp_path / "ollama.pid"
    bad.write_text("not-a-pid")
    assert ollama_ctl.stop_posix(bad) == "not running"
    assert not bad.exists()


def test_posix_stop_refuses_a_pid_owned_by_another_user(tmp_path, monkeypatch):
    def denied(pid, sig):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(ollama_ctl.os, "kill", denied)
    pid_file = tmp_path / "ollama.pid"
    pid_file.write_text("1")
    assert ollama_ctl.stop_posix(pid_file).startswith("refused")
