# Skills provenance

The project-local skill copies in `.claude/skills/` are git-ignored; `docs/skills-manifest.sha256` (committed) lists every file with its
SHA-256 so any checkout can prove its copies are exactly these. Check: `PY tools/verify_skills.py` (read-only; fails on any changed,
missing or unexpected file, and checks the policy hash and the `CLAUDE.md` import).

| Source | Release | Archive SHA-256 (GitHub tag tarball) | Installed |
|---|---|---|---|
| Superpowers (`obra/superpowers`, MIT) | `v7.0.2` | `a0bd5d862537ae2caa9a7b5546b7e597eeabda1b9ca8aa67abbbc967c9f2005e` | 10 skills: brainstorming, executing-plans, finishing-a-development-branch, receiving-code-review, requesting-code-review, systematic-debugging, test-driven-development, using-superpowers, verification-before-completion, writing-plans; licence as `SUPERPOWERS-LICENSE` |
| UI/UX Pro Max (`nextlevelbuilder/ui-ux-pro-max-skill`, MIT) | `v2.15.0` | `633f8b71a7bea2e354ac0792ed2ffde0b7995cbf4eac2c852235e1f8f46400f6` | `ui-ux-pro-max` (from the archive's `.claude/skills/ui-ux-pro-max`); licence as `UIUX-LICENSE` |

Restored on macOS on 2026-12-14. The ten Superpowers skills and `ui-ux-pro-max` were compared with the extracted archives with
`diff -r`: identical. Not installed by policy (docs/skill-policy.md; skills must not dispatch agent fleets): `dispatching-parallel-agents`,
`subagent-driven-development`, plus `using-git-worktrees`, `writing-skills` and `diagnosing-superpowers`, which the project does not use.

History: the Windows setup (2026-12-12) verified 80 files against the shared bundle's `MANIFEST.md` (`verify-local-skills.ps1`). That
bundle is not on this Mac and its manifest was never committed, so the two file sets cannot be compared file by file; the
verifier still accepts that table format.

To update a skill: download the new tagged release, check it, copy the same subset, regenerate the manifest (`sha256sum`-style lines,
paths relative to `.claude/skills/`, sorted, excluding `.DS_Store` and `__pycache__`), record the release and archive hash here, and
review the diff of the manifest in the PR.
