# Security policy

PharmaCortex is a synthetic-data prototype that is not deployed anywhere by this project. Reports are still welcome.

Please do not open a public issue for a vulnerability. Use GitHub's "Report a vulnerability" (private vulnerability reporting) on this repository's Security tab; if it is not available there, open an issue that says only that you have a security report and ask for a private channel, without details.

Scope: the code in this repository (API, authentication, assistant tool boundary, migrations, deployment files). Out of scope: third-party services and models, and anything requiring real patient data (none is used). The threat model is `docs/threat-model.md`; known accepted limits are listed in `docs/security-review.md` and the feature docs.
