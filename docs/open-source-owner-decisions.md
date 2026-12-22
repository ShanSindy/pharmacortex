# Open-source readiness: decisions for the owner

Prepared 2026-12-21 and reviewed 2026-12-22 against main `2adf83f`. Engineering findings, not legal advice. **Nothing here changes the license or any repository setting**; pull request #61 (CONTRIBUTING, SECURITY, readiness table) stays held and this document is independent of it.

## Decisions only the owner can make
1. **License.** The repository has no license, so by default all rights are reserved even though it is public. **Recommendation: Apache License 2.0** — it is permissive, includes an explicit patent grant and a clear contribution clause, and is common for healthcare-informatics tooling. The alternative if reuse should be maximally simple is MIT (no patent grant). A copyleft license (AGPL) would constrain anyone who deploys a modified version and is not recommended for a portfolio project. Adding the license is a one-file change (`LICENSE`, plus `license` in `pyproject.toml` and `frontend/package.json`) after the owner decides; the owner should also confirm that no employer or institution has a claim on the work.
2. **Private vulnerability reporting.** Enable it in the repository's security settings (cannot be done from code); #61 adds a `SECURITY.md` that points to it. Also consider enabling secret scanning and Dependabot alerts.
3. **No institutional endorsement.** The project must not imply endorsement by any employer, university or health system. No tracked file mentions one (checked: `git grep -i vanderbilt` found nothing). Keep it that way in the README, demo material and the repository description.

## Licence compatibility in short
Apache-2.0 can include MIT, BSD, ISC, PSF and Apache-2.0 dependencies without conflict. MPL-2.0 (three Python packages, four frontend build and test tools) is file-level copyleft: it applies only if an MPL-licensed file is modified and redistributed, which this project does not do. LGPL-3.0 (`psycopg`, `psycopg-binary`) is used unmodified as a separately installed library, which is compatible with an Apache-2.0 project; whoever ships a bundle (a container image, an installer) should include the LGPL notice and keep the library replaceable (a normal pip-installed package satisfies this). No GPL or AGPL dependency exists. These are engineering readings of the licence texts, not legal advice; the owner may want a legal review before publishing a binary distribution.

## Dependency licenses (inventory of what is installed locally; not a legal review)
* **Python (92 distributions installed in the project environment):** MIT 44, BSD-family about 21, Apache-2.0 about 12, PSF 1, MPL-2.0 3 (`certifi`, `pathspec`, `hypothesis`; the last two are development tools), **LGPL-3.0 2 (`psycopg`, `psycopg-binary`)**, 2 entries without a license field (this project itself). LGPL applies to the library; using it unmodified as a dependency installed by pip does not extend the license to this project, but anyone who redistributes a bundle (for example a container image) must comply with the LGPL for that component (notice and relinking ability, satisfied by shipping it as a separate installable package).
* **Frontend (114 packages in `node_modules`):** MIT 94, Apache-2.0 9, MPL-2.0 4 (`axe-core`, `@axe-core/playwright`, `lightningcss` and its Windows binary: build and test tools, not shipped to users), BSD/ISC/BlueOak 8. Direct runtime dependencies are `react`, `react-dom`, `react-router` (MIT).
* No GPL or AGPL dependency was found. No dependency was added, upgraded or removed for this check; CI already runs `pip-audit` and `npm audit` for known vulnerabilities.
* The **language model is not bundled and not installed by this project**; its license is the user's responsibility and is recorded in `docs/local-model-evaluation-procedure.md` for the proposed candidates.

## Contributor guidance and security reporting (proposal)
`CONTRIBUTING.md` and `SECURITY.md` in held PR #61 already draft this: synthetic data only, no patient or confidential pharmacy data in issues or pull requests, the assistant stays read-only, evaluation integrity rules (frozen hold-outs are never tuned against), a pull-request checklist (tests, ruff, mypy, frontend checks), Conventional Commits, no AI co-author trailers. For **private vulnerability reporting** the proposal is GitHub's private reporting feature (repository Settings, Security) with a stated expectation: acknowledgement within a few days, no public disclosure before a fix is available, and no real data in reports. The owner must enable that setting; nothing here changes it. #61 remains held until the owner decides.

## Repository content checks (existing tooling and tracked-file searches)
* Tracked files contain no private-key blocks and no token-shaped strings (patterns for PEM keys, GitHub, AWS, Slack and API-key prefixes: no matches), no `.env*`, `.local/`, key or certificate files; secrets are generated into git-ignored `.local/secrets`. The maintainer's e-mail address and local Windows user path appear in no tracked file (0 matches).
* **A scan of the tracked tree does not show that Git history is free of sensitive information.** History was not scanned and was not rewritten; the maintainer's noreply commit identity is used throughout. If assurance for history is wanted, a dedicated scanner run by the owner is the proper tool.
* All data is synthetic (`docs/synthetic-data.md`); the evaluation evidence contains synthetic identifiers only.
* `python tools/repo_guard.py` confirms the checkout identity, remote and commit identity (noreply address) before mutating operations.

## What the project can and cannot say
* **Can say:** synthetic-data prototype of pharmacy-operations decision support; advisory only; the assistant is limited to read-only, schema-validated tools; evaluations are separated into development, frozen hold-out and security tiers; commands and tests are documented (`docs/operations.md`, `docs/demo-walkthrough.md`, `docs/evaluation-reproduction.md`).
* **Must not say:** clinically validated, regulatory-compliant (HIPAA, FDA, or others), production-ready for healthcare, safe for dosing or treatment decisions, endorsed by any organisation, or proven on real pharmacy data.

## Synthetic demonstration
`docs/demo-walkthrough.md` records which steps were executed (through the HTTP API on 2026-12-21) and which were not (the browser screens locally; CI runs the browser and accessibility suite). `docs/evaluation-reproduction.md` lists the commands that reproduce each evaluation; `docs/operations-verification.md` records the backup, restore and migration drill and measured latency.

## Installation and platform notes
* Windows 11 is the primary development platform (project-local PostgreSQL 16, Python 3.14, Node); CI runs the backend suite on Linux, Windows and macOS, and the browser and accessibility suite on Linux. Commands: `docs/operations.md`.
* Local assistant: needs an Ollama-compatible runtime on loopback, not installed or downloaded by the project; without it the application shows the labelled deterministic summary.

## Known limitations to state in the README before promotion
Synthetic data only; one simulated demand generator, so results do not transfer to real pharmacies; forecasting and recommendation policies are evaluated on development data and a small number of frozen hold-outs; no real authentication federation, no multi-tenant isolation, no deployment hardening beyond the documented container; macOS CI occasionally cancels for lack of runner capacity; the model-quality of any local model is unmeasured until the owner authorises a real-model session (`docs/local-model-evaluation-procedure.md`).

## Suggested next steps (owner)
Choose and add the license; enable private vulnerability reporting; review and merge #61 or replace it with its parts; decide on issue and pull-request templates (adopt a standard text); re-read README claims against the list above.
