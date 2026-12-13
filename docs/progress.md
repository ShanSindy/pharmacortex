# PharmaCortex progress ledger

| Date | Step | Result |
|---|---|---|
| 2026-12-12 | Workspace, Ruflo 3.87.0 pinned + hardened, skills copied | done (docs/ruflo-assessment.md) |
| 2026-12-12 | Ollama 0.40.22 portable: archive SHA-256 re-verified, extracted to `.local/ollama`, loopback :11437, cloud disabled | done; RTX 5080 detected (CUDA 13, 14.6 GiB free) |
| 2026-12-12 | Model: `gpt-oss:20b` (Apache-2.0, MXFP4, 13 GB) | 100% GPU resident; warm gen ~150 tok/s; cold load 42 s |
| 2026-12-12 | Skills verification limitation | resolved: `docs/skill-policy.md` + `tools/verify-skills.ps1` PASS |
| 2026-12-12 | Capability inventory | `docs/capability-matrix.md` |
| 2026-12-12 | Synthetic generator, forecasting, risk core, tools, tests | see docs/results |
| 2026-12-12 | Runtime comparison A/B/C (44 cases) | docs/results/runtime_* |

Model choice notes: default dev model Sonnet. No stronger model was needed so far.
| 2026-12-12 | Runtime comparison finished (B gpt-oss/qwen, C qwen full, C gpt-oss subset) | docs/runtime-evaluation.md; decision A+B, Ruflo dev-only |
| 2026-12-12 | Hygiene | ruff clean, mypy clean (7 files), 9 tests pass, pip-audit 0 vulns, gitleaks clean on src/docs/tools/experiments/tests, `requirements-lock.txt` |
| 2026-12-12 | Project Ollama stopped (only .local process); protected repos unchanged | done |
| 2026-12-13 | Correction | verifier ported from PowerShell to `tools/verify_skills.py` (the .ps1 usage line suggested an execution-policy bypass, which the maintainer prohibits; the .ps1 was removed, earlier 'PASS' entries refer to it). Absolute user paths removed from tracked files. Plan: `docs/plan.md`. Skills not auto-discoverable from this session (cwd is another repo); invoked via the Skill tool instead. |
