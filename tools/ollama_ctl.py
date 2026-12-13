"""Start/stop/status for the project-local Ollama (loopback only, cloud disabled, state under .local).
Usage: python tools/ollama_ctl.py start|stop|status      Does not touch any other Ollama install."""
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / ".local" / "ollama" / "ollama.exe"
HOST = "127.0.0.1:11437"


def alive() -> bool:
    try:
        urllib.request.urlopen(f"http://{HOST}/api/version", timeout=2).read()
        return True
    except OSError:
        return False


def start() -> None:
    if alive():
        print("already running"); return
    env = {**os.environ, "OLLAMA_HOST": HOST, "OLLAMA_MODELS": str(ROOT / ".local" / "models"), "OLLAMA_NO_CLOUD": "1", "OLLAMA_ORIGINS": f"http://{HOST}",
           "OLLAMA_KEEP_ALIVE": "5m", "OLLAMA_CONTEXT_LENGTH": "8192", "OLLAMA_TMPDIR": str(ROOT / ".local" / "tmp"), "TEMP": str(ROOT / ".local" / "tmp"), "TMP": str(ROOT / ".local" / "tmp")}
    (ROOT / ".local" / "logs").mkdir(parents=True, exist_ok=True)
    out = open(ROOT / ".local" / "logs" / "ollama.out.log", "ab"); err = open(ROOT / ".local" / "logs" / "ollama.err.log", "ab")
    p = subprocess.Popen([str(EXE), "serve"], cwd=ROOT / ".local", env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW)
    (ROOT / ".local" / "ollama.pid").write_text(str(p.pid))
    for _ in range(40):
        if alive():
            print(f"started pid {p.pid}"); return
        time.sleep(0.5)
    print("did not become ready; see .local/logs/ollama.err.log")


def stop() -> None:
    ps = ("Get-Process ollama* -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '" + str(ROOT / ".local" / "ollama") + "*' } | Stop-Process -Force")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False)
    print("stopped (only processes under .local\\ollama)")


if __name__ == "__main__":
    {"start": start, "stop": stop}.get(sys.argv[1] if len(sys.argv) > 1 else "status", lambda: print("running" if alive() else "stopped"))()
