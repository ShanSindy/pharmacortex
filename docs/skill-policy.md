# PharmaCortex skill policy

Precedence: PharmaCortex safety rules (synthetic data only; no clinical advice; no autonomous orders or inventory changes; application AI limited to
whitelisted read-only tools) and the maintainer's instructions override every skill. Where a skill says to commit, push, merge, publish, delete branches,
dispatch agents or change settings, the repository rules in `CLAUDE.md` and the maintainer's approval govern instead.

- Superpowers skills in `.claude/skills/` are project copies of the shared bundle (never edit them here; the bundle is the source). They must not commit, push,
  publish or spawn agent fleets on their own. Plans contain no commit steps.
- Use `writing-plans` before multi-step work, `test-driven-development` once per implementation task, `systematic-debugging` for any failure,
  `verification-before-completion` before claiming a result, `receiving-code-review`/`requesting-code-review` for review feedback. Do not re-invoke a skill per edit.
- Use `ui-ux-pro-max` for dashboard/UI work only, with `--domain` queries; never `--persist`/`--preview` or an output path inside the repo; run its scripts with `python -B`.
- Native subagents: allowed for narrow read-only research or one independent review, one at a time, concise output, single accountable implementation owner (the main session).
- Ruflo is not used for routine development. Its MCP server stays disabled; use `tools/ruflo.sh` only for explicit experiments.
- Default model: Sonnet. Stronger models only for architecture, security or hard evaluation, with the reason noted in `docs/progress.md`.
