#!/usr/bin/env bash
# Runs the project-local, pinned Ruflo with all state kept inside this repository.
# Never use a global ruflo/claude-flow. Never run `npx ruflo@latest`.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export RUFLO_STATE_DIR="$root/.ruflo-state"      # funnel/consent state: not ~/.ruflo
export CLAUDE_FLOW_AUTO_UPDATE=false              # no update check (it writes ~/.claude-flow)
export RUFLO_AUTO_UPDATE=false
export RUFLO_NO_SKILLS_SH=1
export CLAUDE_FLOW_DEBUG="${CLAUDE_FLOW_DEBUG:-}"
cd "$root"
exec node "$root/node_modules/ruflo/bin/ruflo.js" "$@"
