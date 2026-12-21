# Contributing to PharmaCortex

PharmaCortex is an independent portfolio project built on **synthetic data only**. It is not a medical device and gives no clinical advice; contributions must keep it that way.

## Ground rules
- No real patient, employer or pharmacy data, ever, in code, tests, fixtures, screenshots, issues or pull requests.
- The assistant stays read-only and limited to the whitelisted tools in `src/pharmacortex/tools.py`. No change may add file, network, shell, SQL, purchasing or inventory-changing capability to it.
- Evaluation integrity: frozen hold-outs (`evals/holdout*/`) and the sealed seeds in `evals/policy_registry.json` are not run to tune anything; corrections to published evidence are appended, not rewritten.
- The default recommendation policy changes only through the protocol in `docs/candidate-selection-protocol.md`.

## Workflow
Focused branch, tests, local verification, Conventional Commit, pull request, green CI on the exact head, merge commit. No force-pushes or direct pushes to `main`. Commands, ports and test gates: `docs/operations.md`. Security-sensitive changes (authentication, the assistant, migrations) need a written threat note in the pull request.

## Pull request checklist
Summary, the confirmed problem and its root cause, the design, regression tests that fail without the change, local test results, security implications, evaluation limits (for anything touching a result), migration impact, known limitations.
