"""Read-only check of PharmaCortex's project-local skill copies (.claude/skills, git-ignored) against a SHA-256 manifest and this project's
policy. Usage: PY tools/verify_skills.py [manifest] (PY = .venv/bin/python or .venv/Scripts/python).
Default manifest: docs/skills-manifest.sha256 (committed; upstream sources in docs/skills-provenance.md). Also accepts the shared bundle's
MANIFEST.md table, or PHARMACORTEX_SKILLS_MANIFEST. Fails on any changed, missing or unexpected file. Writes nothing."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / "docs" / "skills-manifest.sha256"
IGNORED_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def parse_manifest(text: str) -> dict[str, str]:
    """`<sha256>  [./]path` lines (sha256sum) or `| `path` | `sha256` |` rows (bundle MANIFEST.md)."""
    out = {}
    for line in text.splitlines():
        if m := re.match(r"^([0-9a-f]{64}) [ *](?:\./)?(\S.*)$", line):
            out[m.group(2)] = m.group(1)
        elif m := re.match(r"^\| `([^`]+)` \| `([0-9a-f]{64})`", line):
            out[m.group(1)] = m.group(2)
    return out


def _counted(rel: Path) -> bool:
    return rel.name not in IGNORED_NAMES and "__pycache__" not in rel.parts


def check(skills: Path, manifest: dict[str, str]) -> dict:
    present = {p.relative_to(skills).as_posix() for p in skills.rglob("*") if p.is_file() and _counted(p.relative_to(skills))}
    mismatched = sorted(r for r in manifest if r in present and sha(skills / r) != manifest[r])
    missing = sorted(r for r in manifest if r not in present)
    return {"matching": len(manifest) - len(mismatched) - len(missing), "expected": len(manifest), "mismatched": mismatched,
            "missing": missing, "unexpected": sorted(present - manifest.keys()),
            "folders": sum(1 for p in skills.iterdir() if p.is_dir())}


def main(argv: list[str]) -> int:
    path = Path(argv[0] if argv else os.environ.get("PHARMACORTEX_SKILLS_MANIFEST") or DEFAULT_MANIFEST)
    manifest = parse_manifest(path.read_text(encoding="utf8"))
    r = check(ROOT / ".claude" / "skills", manifest)
    expected_folders = len({k.split("/")[0] for k in manifest if "/" in k})
    policy_ok = sha(ROOT / "docs/skill-policy.md") == (ROOT / "docs/skill-policy.sha256").read_text().split()[0].lower()
    import_ok = "@docs/skill-policy.md" in (ROOT / "CLAUDE.md").read_text(encoding="utf8").splitlines()
    ignored = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", ".claude/skills/ui-ux-pro-max/SKILL.md"]).returncode == 0
    print(f"manifest: {path.name}; files matching: {r['matching']} / {r['expected']}")
    print(f"mismatched: {r['mismatched']}; missing: {r['missing']}; unexpected: {r['unexpected']}")
    print(f"skill folders: {r['folders']} / {expected_folders}; policy hash ok: {policy_ok}; imported by CLAUDE.md: {import_ok}; "
          f"skills path git-ignored: {ignored}")
    passed = (r["matching"] == r["expected"] > 0 and not r["unexpected"] and r["folders"] == expected_folders
              and policy_ok and import_ok and ignored)
    print("RESULT:", "PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
