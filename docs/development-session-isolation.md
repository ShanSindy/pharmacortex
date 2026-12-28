# Development session isolation (several agents or editors on one machine)

Incident: two sessions on one Windows machine used the same generic temporary script path (`$TEMP/sync.sh`). One session's script overwrote the other's, and a run
executed in the wrong repository. Only `git fetch` ran there (the branch did not exist, so the merge and push failed), but nothing in the process would have stopped a worse outcome.

## Rules
1. **Verify identity before every mutation** (push, merge, branch delete, PR merge): `python tools/repo_guard.py [--repo PATH] [--branch NAME] [--expect SHA] [--clean]` checks the repository root, that `origin` (fetch and push) is
   `ShanSindy/pharmacortex`, the commit identity, and optionally the active branch, independent of the shell's current directory. Exit 3 means abort.
2. **Name the repository explicitly**: `git -C <abs path> ...` and `gh -R ShanSindy/pharmacortex ...`; do not rely on the current directory.
3. **Never use generic shared paths** (`$TEMP/sync.sh`, `/tmp/test.py`, `$TEMP/out.json`). Use a session-specific folder (for example the Claude session scratchpad, or
   `$TEMP/pharmacortex-<session id>/`) and project-specific, unlikely-to-collide file names. Scripts that mutate a repository start with the guard and `cd` to an absolute path.
4. **Do not touch what you did not create**: other projects' repositories, databases, ports, processes and temp files. Check ownership (path, creator, project name) before deleting.
5. **Ports and databases**: this project uses its own embedded PostgreSQL (127.0.0.1:54329, database `pharmacortex`, per-checkout test database from `dev_db.test_database_name()`); do not
   use another project's. Start and stop only the instance this session started (`python tools/dev_db.py start|stop`); other PostgreSQL processes on the machine are not yours.
6. **Worktrees** get unique sibling folders (`pharmacortex-<purpose>`), are created from an explicit commit, and are removed by the session that made them.

## Other collision risks found (not code defects, listed for awareness)
- Shared `%TEMP%` for pytest basetemp, logs and `nohup` outputs: use per-session paths.
- Shared git worktree metadata: `git worktree add` from one checkout writes into that repository's `.git`; do not run two sessions' worktree commands against one repository at once.
- The test database name is per checkout, but two sessions in the same checkout share it and migrate it (`alembic downgrade base`) at test start: run the API tests from one session at a time per checkout.
- GitHub CLI default repository comes from the current directory's remote: always pass `-R`.

`tools/repo_guard.py` only reads; it does not enforce anything by itself. It is a safeguard for people and agents who run it, not a security boundary.

## Integrating pull requests

Use `python tools/merge_pr.py update|merge PR --branch NAME --expect SHA`, never a hand-written `cd` and `git` loop. A script once `cd`-ed into a plain leftover
folder inside the repository, git silently acted on the main checkout, and a merged branch was pushed again.

The tool works only on GitHub, on `github.com/ShanSindy/pharmacortex` by name. It uses no checkout, worktree, temporary file or `git push`, so those cannot be the
wrong one. It refuses a PR that is not open at exactly the stated branch and head. `update` adds GitHub's own merge of `main` to the PR branch and fails on a
conflict. `merge` also needs the head to contain `main` and all five checks to have succeeded on it, and confirms the PR is merged afterwards.
It does not check reviews or authorization: those remain the maintainer's process.

**By hand (conflicts only).** Work in a linked worktree under `.local/wt/`, run
`python tools/repo_guard.py --repo <absolute path> --branch NAME --expect SHA --clean` first, check the PR is still open, and push one named branch with `--no-follow-tags` and without force.

## Branch protection does not require the Windows check (open, owner action)

`main` requires four of the five checks. "Backend on Windows (project-local dev database)" runs on every PR but GitHub would allow a merge while it fails.
`merge_pr.py` requires it; a merge from the web page or `gh pr merge` does not.

Proposed correction, to be made by the owner: Settings, Branches, the rule for `main`, "Require status checks to pass before merging", add
"Backend on Windows (project-local dev database)" with source GitHub Actions. Keep "require branches to be up to date". No setting has been changed from this repository's tooling.
