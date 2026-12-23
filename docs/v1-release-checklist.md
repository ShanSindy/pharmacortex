# Version 1.0 release checklist (prepared; no tag created)

Scope of 1.0: the synthetic-data portfolio release of PharmaCortex. It is **not** a production, clinical or regulatory release. Tick each item with the evidence named; an item that cannot be ticked is listed as a blocker or a stated limitation, never silently dropped.

## A. Code and tests (on the exact commit to be tagged)
- [ ] Backend suite passes: `PY -m pytest -q` (record passed/skipped counts)
- [ ] `PY -m ruff check src tests tools evals experiments` and `PY -m mypy src` clean
- [ ] Frontend: `npx tsc --noEmit -p .`, `npm test`, `npm run build`
- [ ] Operational drill: `PY experiments/operational_drill.py` all passed (backup, restore, migration revision, append-only protection, refusal to drop or overwrite the operational database)
- [ ] Migrations: `PY -m alembic upgrade head` on a fresh database and `PY -m alembic current` shows the head revision (0005 at the time of writing); the migration tests in the suite pass (for example `tests/test_auth_source_throttle.py::test_the_migration_upgrades_and_downgrades_cleanly_and_the_runtime_role_can_use_the_table`, `tests/test_active_model_invariant.py`)
- [ ] CI on the tagged commit: all five jobs (Backend, Backend on Windows, Backend on macOS, Browser and accessibility, Frontend) **passed**; a cancelled job is not a pass
- [ ] Default recommendation policy unchanged (`recommend(..., trigger="lead_only")`), its output pinned by the hold-out tests; sealed seeds 9401-9403 never executed
- [ ] `git status` clean; no conflict markers; no secrets in the tracked tree (`gitleaks detect --no-git` or equivalent); history scanning is a separate owner decision

## B. Documentation
- [ ] README: status, what it does, synthetic-data and not-a-medical-device statements, how to run, known limitations
- [ ] `docs/architecture.md` current (layers, assistant boundaries, memo and snapshot ownership)
- [ ] `docs/demo-walkthrough.md` distinguishes what was executed (and how: API or browser, local or CI) from what was not
- [ ] `docs/known-limitations.md` and `docs/release-readiness.md` reflect the tagged commit; counts, heads and pull-request states re-checked on that commit
- [ ] `docs/owner-acceptance-walkthrough.md` run once by the owner (isolated demo database; parts A-C and E)
- [ ] Public-documentation scan repeated on the tagged tree: no usernames, absolute home paths, emails, keys or tokens; no runtime binaries, model files or approval artifacts committed
- [ ] `docs/evaluation-reproduction.md` commands still run as written
- [ ] Changelog or release notes listing the merged pull requests since the last summary

## C. Owner decisions (not engineering tasks)
- [ ] Licence (Apache-2.0 recommended; `docs/open-source-owner-decisions.md`), added by the owner if chosen
- [ ] Private vulnerability reporting enabled or not (repository setting); `SECURITY.md` and `CONTRIBUTING.md` (held PR #61)
- [ ] The assistant's role in 1.0. Recommended: ship it optional and labelled experimental (first `qwen3:8b` development measurement: 69.1% / 77.5% grounded correctness, `docs/local-model-qwen3-8b-failure-analysis.md`); the alternative is to disable it by default. The numeric criteria for making it a default feature are the owner's
- [ ] Whether the frozen assistant evaluation runs (separate authorization, after the shared runtime is free and a bounded development-only correction cycle); sealed seeds 9401-9403 stay sealed
- [ ] Release notes wording reviewed; no endorsement, clinical, regulatory or production claim

## D. Tagging (owner, after A-C)
- [ ] `git tag -a v1.0.0 <sha> -m "PharmaCortex 1.0.0 (synthetic-data portfolio release)"` and `git push origin v1.0.0`, or a GitHub release from that tag
- [ ] Post-tag: CI on the tag (if configured) and the release page checked

Not part of 1.0: deployment, TLS, production secret management, real data, autonomous ordering, clinical advice, external telemetry.
