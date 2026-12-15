"""Supply chain: every Python dependency is pinned to one version AND to the SHA-256 of its published files, so pip refuses a
substituted download (hash-checking mode). The container's runtime pins are a subset of the development lock, same versions."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def entries(path: Path) -> dict[str, tuple[str, set[str]]]:
    """name -> (version, hashes) from a pip requirements file with continuation lines."""
    text = re.sub(r"\\\n\s*", " ", path.read_text())
    out = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)(.*)$", line)
        assert m, f"{path.name}: not an exact pin: {line!r}"
        hashes = set(re.findall(r"--hash=sha256:([0-9a-f]{64})", m.group(3)))
        assert hashes, f"{path.name}: {m.group(1)} has no --hash"
        out[re.sub(r"[-_.]+", "-", m.group(1).lower())] = (m.group(2), hashes)
    return out


def test_development_lock_pins_every_package_by_version_and_hash():
    lock = entries(ROOT / "requirements-lock.txt")
    assert len(lock) >= 80
    assert {"fastapi", "sqlalchemy", "psycopg", "pixeltable-pgserver", "pip-audit"} <= lock.keys()


def test_runtime_pins_are_a_hashed_subset_of_the_development_lock():
    lock, runtime = entries(ROOT / "requirements-lock.txt"), entries(ROOT / "deploy" / "requirements-runtime.txt")
    assert runtime and runtime.keys() <= lock.keys()
    for name, (version, hashes) in runtime.items():
        assert version == lock[name][0], name
        assert hashes <= lock[name][1], name
    assert "pixeltable-pgserver" not in runtime and "pytest" not in runtime


def test_installs_use_the_hashed_files():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert ci.count("pip install --require-hashes -r requirements-lock.txt") == 3
    assert "pip install --require-hashes --no-deps -r requirements-runtime.txt" in (ROOT / "deploy" / "Dockerfile").read_text()
