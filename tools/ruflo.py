"""Cross-platform launcher for the project-local, pinned Ruflo (Windows, macOS, Linux): `python tools/ruflo.py <args>`.
Runs only node_modules/ruflo (installed by `npm ci`; never a global or `npx ...@latest` copy), keeps its state in .ruflo-state/
and turns its update checks off. Node: PHARMACORTEX_NODE, else the project-local .local/tools/node, else `node` on PATH.
Ruflo is an optional development experiment (docs/ruflo-assessment.md); its MCP server stays disabled."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def node_path(platform: str = sys.platform, env: Mapping[str, str] = os.environ, root: Path = ROOT,
              which: Callable[[str], str | None] = shutil.which) -> str | None:
    if explicit := env.get("PHARMACORTEX_NODE"):
        return explicit
    local = root / ".local" / "tools" / "node" / ("node.exe" if platform == "win32" else "bin/node")
    return str(local) if local.is_file() else which("node")


def ruflo_env(base: Mapping[str, str], root: Path = ROOT) -> dict[str, str]:
    return {**base, "RUFLO_STATE_DIR": str(root / ".ruflo-state"), "CLAUDE_FLOW_AUTO_UPDATE": "false", "RUFLO_AUTO_UPDATE": "false",
            "RUFLO_NO_SKILLS_SH": "1", "npm_config_update_notifier": "false"}


def command(args: list[str], node: str | None, root: Path = ROOT) -> list[str]:
    if not node:
        raise SystemExit("node not found: set PHARMACORTEX_NODE or put Node 26 in .local/tools/node or on PATH")
    entry = root / "node_modules" / "ruflo" / "bin" / "ruflo.js"
    if not entry.is_file():
        raise SystemExit("node_modules/ruflo is missing: run `npm ci` in the repository root (pinned, install scripts disabled)")
    return [node, str(entry), *args]


def main(argv: list[str]) -> int:
    return subprocess.call(command(argv, node_path()), cwd=ROOT, env=ruflo_env(os.environ))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
