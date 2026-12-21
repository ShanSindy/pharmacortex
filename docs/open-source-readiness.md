# Open-source readiness (task Q): findings and decisions for the owner

Checked on main `4a76760`. Nothing here is a legal opinion.

| Item | State | Action |
|---|---|---|
| License | **None.** Without a license the code is all-rights-reserved even though the repository is public. | **Owner decision**: choose a license (the choice is the owner's, not an engineering default) and add `LICENSE`. Check dependency licenses against it (requirements-lock.txt, frontend lockfile). |
| Personal data in tracked files | Scanned tracked files for the maintainer's e-mail and local user paths: none found outside the generated evidence under `docs/results` and `docs/progress.md` history lines. Commits use the GitHub noreply address. | Re-scan before any announcement. |
| Secrets | `.env*`, `.local/`, key files are untracked and ignored; `deploy/secrets/README.md` only describes the layout. CI uses no repository secrets for tests. | Keep secret scanning on; rotate nothing needed. |
| Security policy | Added `SECURITY.md` (private reporting via GitHub). | Owner: enable private vulnerability reporting in repository settings (cannot be done from code). |
| Contribution rules | Added `CONTRIBUTING.md` (synthetic data only, read-only assistant, evaluation integrity, PR checklist). | Owner review. |
| Code of conduct, issue/PR templates | Absent. | Optional; adopt a standard text rather than writing one. |
| Claims | README states the project is a synthetic-data prototype and not a medical device; evaluation docs state development vs validation tiers. | Before public promotion, re-read for claims that imply real-world effectiveness; the evaluation docs already say results are synthetic. |
| Models | The assistant uses a local model through Ollama (not bundled, not installed by this project). Model licenses apply to the user's chosen model. | State this in the README if the project is promoted. |
| Reproducibility | Lockfiles, per-checkout test databases, seeds and versioned evaluation code. | Fine. |
