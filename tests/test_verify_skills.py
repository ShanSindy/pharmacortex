"""The project-local skill copies (git-ignored) are checked against a committed SHA-256 manifest, so any checkout on any OS can prove its
copies are the reviewed upstream files and nothing else was added. The Windows-era bundle MANIFEST table format still works."""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import verify_skills  # noqa: E402


def h(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def test_both_manifest_formats_parse():
    text = (f"{h(b'a')}  ./alpha/SKILL.md\n{h(b'b')}  beta/x.md\n# comment\n"
            f"| `gamma/SKILL.md` | `{h(b'c')}` | 3 |\n| file | sha | size |\n")
    assert verify_skills.parse_manifest(text) == {"alpha/SKILL.md": h(b"a"), "beta/x.md": h(b"b"), "gamma/SKILL.md": h(b"c")}


def make(tmp_path, files):
    for rel, data in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(data)
    return tmp_path


def test_matching_copies_pass(tmp_path):
    skills = make(tmp_path, {"a/SKILL.md": b"1", "b/SKILL.md": b"2", "LICENSE": b"L"})
    r = verify_skills.check(skills, {"a/SKILL.md": h(b"1"), "b/SKILL.md": h(b"2"), "LICENSE": h(b"L")})
    assert r == {"matching": 3, "expected": 3, "mismatched": [], "missing": [], "unexpected": [], "folders": 2}


def test_changed_missing_and_added_files_are_all_reported(tmp_path):
    skills = make(tmp_path, {"a/SKILL.md": b"tampered", "a/extra.md": b"injected instructions", "c/SKILL.md": b"new skill"})
    r = verify_skills.check(skills, {"a/SKILL.md": h(b"1"), "b/SKILL.md": h(b"2")})
    assert r["matching"] == 0 and r["mismatched"] == ["a/SKILL.md"] and r["missing"] == ["b/SKILL.md"]
    assert r["unexpected"] == ["a/extra.md", "c/SKILL.md"]


def test_os_metadata_files_are_not_unexpected(tmp_path):
    skills = make(tmp_path, {"a/SKILL.md": b"1", "a/.DS_Store": b"x", "a/__pycache__/m.cpython-314.pyc": b"x", "Thumbs.db": b"x"})
    assert verify_skills.check(skills, {"a/SKILL.md": h(b"1")})["unexpected"] == []


def test_committed_manifest_lists_the_policy_approved_skills():
    names = {p.split("/")[0] for p in verify_skills.parse_manifest((ROOT / "docs" / "skills-manifest.sha256").read_text())}
    assert names == {"brainstorming", "executing-plans", "finishing-a-development-branch", "receiving-code-review", "requesting-code-review",
                     "systematic-debugging", "test-driven-development", "using-superpowers", "verification-before-completion",
                     "writing-plans", "ui-ux-pro-max", "SUPERPOWERS-LICENSE", "UIUX-LICENSE"}
    # Skills that dispatch agent fleets are deliberately not installed (docs/skill-policy.md).
    assert not names & {"dispatching-parallel-agents", "subagent-driven-development"}
