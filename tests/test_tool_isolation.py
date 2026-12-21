"""Pins the assumption behind docs/assistant-execution-isolation.md: assistant tool code does no database, network, file or process work."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "pharmacortex"
FORBIDDEN = re.compile(r"\b(subprocess|socket|urllib|requests|httpx|sqlalchemy|psycopg|open\(|os\.system|Popen|threading|asyncio)\b")


def test_the_tool_module_performs_no_io_or_process_work():
    text = (SRC / "tools.py").read_text(encoding="utf-8")
    code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    hits = sorted(set(FORBIDDEN.findall(code)))
    assert not hits, f"tools.py now uses {hits}: revisit docs/assistant-execution-isolation.md (tools may need a hard timeout or subprocess isolation)"
