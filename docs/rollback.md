# Rollback
Everything is inside the project folder. Full removal: delete that folder (nothing global to undo; verified `~/.claude/settings.json`, `~/.gitconfig` unchanged, no `~/.ruflo`, `~/.claude-flow`, `~/.swarm`).
Partial: remove Ruflo only: `npm uninstall ruflo`, delete `.claude-flow/ .swarm/ .ruflo-state/ .mcp.json`, restore `docs/ruflo-init-originals/*` if wanted. Skills: delete `.claude/skills/` (copies; the bundle is untouched). Ollama (if extracted): delete `.local/`.
