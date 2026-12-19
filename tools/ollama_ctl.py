"""Start/stop/status for the project-local Ollama (loopback only, cloud disabled, state under .local).
Usage: python tools/ollama_ctl.py start|stop|status      Does not touch any other Ollama install.
Executable: .local/ollama/ollama.exe (Windows) or .local/ollama/ollama (macOS/Linux, from the release archive)."""
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLLAMA_DIR = ROOT / ".local" / "ollama"
PID_FILE = ROOT / ".local" / "ollama.pid"
HOST = "127.0.0.1:11437"


def exe_path(platform: str = sys.platform) -> Path:
    return OLLAMA_DIR / ("ollama.exe" if platform == "win32" else "ollama")


def detach_kwargs(platform: str = sys.platform) -> dict:
    """Keep the server running after this script exits: detached, windowless process group on Windows, a new session elsewhere."""
    return {"creationflags": 0x200 | 0x08000000} if platform == "win32" else {"start_new_session": True}   # NEW_PROCESS_GROUP | NO_WINDOW (not DETACHED_PROCESS)


def alive() -> bool:
    try:
        urllib.request.urlopen(f"http://{HOST}/api/version", timeout=2).read()
        return True
    except OSError:
        return False


def start() -> None:
    if alive():
        print("already running"); return
    tmp = ROOT / ".local" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "OLLAMA_HOST": HOST, "OLLAMA_MODELS": str(ROOT / ".local" / "models"), "OLLAMA_NO_CLOUD": "1", "OLLAMA_ORIGINS": f"http://{HOST}",
           "OLLAMA_KEEP_ALIVE": "5m", "OLLAMA_CONTEXT_LENGTH": "8192", "OLLAMA_TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp), "TMPDIR": str(tmp)}
    (ROOT / ".local" / "logs").mkdir(parents=True, exist_ok=True)
    out = open(ROOT / ".local" / "logs" / "ollama.out.log", "ab"); err = open(ROOT / ".local" / "logs" / "ollama.err.log", "ab")
    p = subprocess.Popen([str(exe_path()), "serve"], cwd=ROOT / ".local", env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                         **detach_kwargs())
    PID_FILE.write_text(str(p.pid))
    for _ in range(40):
        if alive():
            print(f"started pid {p.pid}"); return
        time.sleep(0.5)
    print("did not become ready; see .local/logs/ollama.err.log")


def owned(pid: int) -> bool:
    """True only if the process runs this project's Ollama executable (never another install)."""
    try:
        exe = os.readlink(f"/proc/{pid}/exe")  # Linux
    except OSError:
        r = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True, check=False)
        exe = r.stdout.strip()
    return bool(exe) and Path(exe).resolve().is_relative_to(OLLAMA_DIR.resolve())


def stop_posix(pid_file: Path = PID_FILE) -> str:
    """Stop the server started by start(): its whole session (server plus model runners), after checking ownership.
    A PID reused by another of this user's processes between the check and the signal is not excluded (a microsecond window)."""
    if not pid_file.is_file():
        return "not running"
    try:
        pid = int(pid_file.read_text().strip())
        os.kill(pid, 0)
    except (ValueError, ProcessLookupError):
        pid_file.unlink()
        return "not running"
    except PermissionError:
        return "refused: the recorded pid belongs to another user"
    if not owned(pid):
        return f"refused: pid {pid} is not the project-local Ollama"
    os.killpg(pid, signal.SIGTERM)
    for _ in range(40):  # wait so that an immediate start does not find the old server
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.25)
    pid_file.unlink()
    return f"stopped pid {pid}"


def stop() -> None:
    if sys.platform != "win32":
        print(stop_posix()); return
    ps = ("Get-Process ollama* -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '" + str(OLLAMA_DIR) + "*' } | Stop-Process -Force")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False, creationflags=0x08000000)   # CREATE_NO_WINDOW: no PowerShell window
    print("stopped (only processes under .local\\ollama)")


if __name__ == "__main__":
    {"start": start, "stop": stop}.get(sys.argv[1] if len(sys.argv) > 1 else "status", lambda: print("running" if alive() else "stopped"))()
