# Contributing to PharmaCortex

PharmaCortex is an independent portfolio project built on **synthetic data only**. It is not a medical device and gives no clinical advice;
contributions must keep it that way.

**No license has been chosen yet.** There is no `LICENSE` file, so the code is not licensed for reuse or redistribution. Until the maintainer
chooses one, please open an issue before preparing a change.

Report vulnerabilities as described in `SECURITY.md`, not in an ordinary issue or pull request. The pull request description below applies to
hardening work and to fixes agreed with the maintainer; it is not a place to disclose an unfixed vulnerability.

## Ground rules
- No real patient, employer or pharmacy data, ever, in code, tests, fixtures, screenshots, issues or pull requests.
- The assistant stays read-only and limited to the whitelisted tools in `src/pharmacortex/tools.py`. No change may add file, network, shell,
  SQL, purchasing or inventory-changing capability to it.
- Evaluation integrity: frozen hold-outs (`evals/holdout*/`) and the sealed seeds in `evals/policy_registry.json` are not run to tune anything;
  corrections to published evidence are appended, not rewritten.
- The default recommendation policy changes only through the protocol in `docs/candidate-selection-protocol.md`.

## Setup and checks
Setup, ports, test databases and what CI runs are in `docs/operations.md`. Use the project's virtual environment. Before opening a pull request,
run `python tools/check.py --full`; page changes also need the browser and accessibility suite, which CI runs. The individual checks are:
`python -m ruff check src tests tools evals experiments`, `python -m mypy src`, `python -m pytest -q`, and in `frontend/` `npm test`,
`npx --no-install tsc --noEmit -p .` and `npm run build` (in Windows PowerShell use `npm.cmd` and `npx.cmd`).

## Workflow
Focused branch, tests, local verification, Conventional Commit, pull request, green CI on the exact head, merge commit by the maintainer. No
force-pushes or direct pushes to `main`. Security-sensitive changes (authentication, the assistant, migrations) need a written threat note in
the pull request.

## Pull request description
Summary, the confirmed problem and its root cause, the design, regression tests that fail without the change, local test results, security
implications, evaluation limits (for anything touching a result), migration impact, known limitations.
