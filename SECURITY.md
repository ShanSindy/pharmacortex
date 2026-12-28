# Security policy

PharmaCortex is a synthetic-data prototype that is not deployed anywhere by this project. Reports are still welcome.

## Reporting a vulnerability
Please do not describe a vulnerability in a public issue or pull request. GitHub private vulnerability reporting is **not currently enabled** on
this repository. If the repository's Security tab offers "Report a vulnerability", use it. Otherwise open an issue that says only that you have a
security report and asks for a private channel, without any detail, and wait for the maintainer to arrange one. Do not open a pull request that
fixes or demonstrates an unfixed vulnerability either. No response time is promised.

Never include real patient, pharmacy or employer data, or real credentials, in a report.

## Scope
The code on `main` in this repository (API, authentication, assistant tool boundary, migrations, deployment files). Earlier commits and tags are
not maintained. Out of scope: third-party services and models, and anything that would require real patient data (none is used). The threat model
is `docs/threat-model.md`; known accepted limits are listed in `docs/security-review.md` and the feature documents.
