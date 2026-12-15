"""Integrity check for the frozen AI hold-out v3: every frozen file must match the SHA-256 recorded in SPEC.md (line endings normalised,
so a Windows checkout with CRLF verifies the same). Used by run.py and compare.py, and by the test suite."""
import hashlib
from pathlib import Path

FROZEN = ["make_cases.py", "scorer.py", "run.py", "compare.py", "freeze.py", "cases.json"]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def check(folder: Path) -> dict[str, str]:
    spec = (folder / "SPEC.md").read_text(encoding="utf8")
    hashes = {}
    for name in FROZEN:
        h = digest(folder / name)
        if f"`{name}` sha256 `{h}`" not in spec:
            raise SystemExit(f"{name} does not match the hash recorded in SPEC.md; hold-out v3 is not frozen")
        hashes[name] = h
    return hashes
