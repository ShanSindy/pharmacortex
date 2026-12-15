"""Read-only check of PharmaCortex's project-local skill copies against the shared bundle MANIFEST and this
project's policy. Usage: PY tools/verify_skills.py (PY = .venv/bin/python or .venv/Scripts/python) <path-to-MANIFEST.md>
(or set PHARMACORTEX_SKILLS_MANIFEST). Writes nothing."""
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
manifest = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PHARMACORTEX_SKILLS_MANIFEST", ""))
skills = root / ".claude" / "skills"
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731

ok, bad = 0, []
for line in manifest.read_text(encoding="utf8").splitlines():
    m = re.match(r"^\| `([^`]+)` \| `([0-9a-f]{64})`", line)
    if not m:
        continue
    f = skills / m.group(1)
    if f.is_file() and sha(f) == m.group(2):
        ok += 1
    else:
        bad.append(m.group(1))
folders = sum(1 for p in skills.iterdir() if p.is_dir())
policy_ok = sha(root / "docs/skill-policy.md") == (root / "docs/skill-policy.sha256").read_text().split()[0].lower()
import_ok = "@docs/skill-policy.md" in (root / "CLAUDE.md").read_text(encoding="utf8").splitlines()
ignored = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", ".claude/skills/ui-ux-pro-max/SKILL.md"]).returncode == 0
print(f"manifest files matching: {ok} / 80; mismatched or missing: {len(bad)} {bad}")
print(f"skill folders: {folders} / 11; policy hash ok: {policy_ok}; imported by CLAUDE.md: {import_ok}; skills path git-ignored: {ignored}")
passed = ok == 80 and not bad and folders == 11 and policy_ok and import_ok and ignored
print("RESULT:", "PASS" if passed else "FAIL")
sys.exit(0 if passed else 1)
