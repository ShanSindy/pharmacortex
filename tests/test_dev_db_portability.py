"""The dev database tool must not assume Windows: binary names, process detachment and the client environment depend on the platform."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import dev_db  # noqa: E402


def test_binary_names_have_the_exe_suffix_only_on_windows():
    assert dev_db.exe_path("psql", "win32").name == "psql.exe"
    assert dev_db.exe_path("psql", "darwin").name == "psql"
    assert dev_db.exe_path("pg_ctl", "linux").name == "pg_ctl"


def test_server_is_detached_with_windows_flags_or_a_new_posix_session():
    # CREATE_NEW_PROCESS_GROUP (0x200) | CREATE_NO_WINDOW (0x08000000); literal values because the constants exist only on Windows.
    # Not DETACHED_PROCESS: a detached parent has no console, so every console program it starts (pg_ctl -> postgres.exe) opens a new visible window.
    assert dev_db.detach_kwargs("win32") == {"creationflags": 0x200 | 0x08000000}
    if sys.platform == "win32":
        assert 0x200 | 0x08000000 == subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    assert dev_db.detach_kwargs("darwin") == {"start_new_session": True}


def test_client_environment_carries_the_password_and_only_platform_essentials(monkeypatch):
    monkeypatch.setenv("SYSTEMROOT", r"D:\Win")
    monkeypatch.setenv("PATH", "/usr/bin")
    win = dev_db.pg_env("pw", "win32")
    assert win == {"PGPASSWORD": "pw", "SYSTEMROOT": r"D:\Win"}
    mac = dev_db.pg_env("pw", "darwin")
    assert mac["PGPASSWORD"] == "pw" and "SYSTEMROOT" not in mac and mac["PATH"] == "/usr/bin"


def test_quiet_kwargs_hide_console_windows_only_on_windows():
    assert dev_db.quiet_kwargs("win32") == {"creationflags": 0x08000000}
    assert dev_db.quiet_kwargs("darwin") == {} and dev_db.quiet_kwargs("linux") == {}
