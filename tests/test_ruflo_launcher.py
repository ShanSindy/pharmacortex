"""The pinned Ruflo must start the same way on Windows, macOS and Linux, from this repository only, with its state kept here and its
update checks off. Ruflo itself stays an optional development experiment (docs/ruflo-assessment.md)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ruflo  # noqa: E402


@pytest.mark.parametrize("platform, rel", [("win32", ".local/tools/node/node.exe"), ("darwin", ".local/tools/node/bin/node"),
                                           ("linux", ".local/tools/node/bin/node")])
def test_project_local_node_is_preferred_per_platform(tmp_path, platform, rel):
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text("")
    assert ruflo.node_path(platform, env={}, root=tmp_path, which=lambda _: "/usr/bin/node") == str(tmp_path / rel)


def test_explicit_node_wins_then_path_is_the_fallback(tmp_path):
    assert ruflo.node_path("darwin", env={"PHARMACORTEX_NODE": "/opt/n"}, root=tmp_path, which=lambda _: None) == "/opt/n"
    assert ruflo.node_path("darwin", env={}, root=tmp_path, which=lambda _: "/usr/bin/node") == "/usr/bin/node"
    assert ruflo.node_path("win32", env={}, root=tmp_path, which=lambda _: None) is None


def test_environment_keeps_state_in_the_repository_and_disables_updates(tmp_path):
    env = ruflo.ruflo_env({"PATH": "/bin", "CLAUDE_FLOW_AUTO_UPDATE": "true"}, root=tmp_path)
    assert env["RUFLO_STATE_DIR"] == str(tmp_path / ".ruflo-state")
    assert env["CLAUDE_FLOW_AUTO_UPDATE"] == env["RUFLO_AUTO_UPDATE"] == "false"
    assert env["RUFLO_NO_SKILLS_SH"] == "1" and env["npm_config_update_notifier"] == "false"
    assert env["PATH"] == "/bin"


def test_missing_node_or_install_is_a_clear_error_not_a_download(tmp_path):
    with pytest.raises(SystemExit, match="node"):
        ruflo.command(["--version"], node=None, root=tmp_path)
    with pytest.raises(SystemExit, match="npm ci"):
        ruflo.command(["--version"], node="/usr/bin/node", root=tmp_path)
    entry = tmp_path / "node_modules" / "ruflo" / "bin" / "ruflo.js"
    entry.parent.mkdir(parents=True); entry.write_text("")
    assert ruflo.command(["--version"], node="/n", root=tmp_path) == ["/n", str(entry), "--version"]


def test_claude_settings_name_no_operating_system():
    """The project settings are shared by Windows and macOS checkouts; the generated Ruflo block must not claim one OS."""
    cfg = json.loads((ROOT / ".claude" / "settings.json").read_text())
    assert "platform" not in cfg.get("claudeFlow", {})
    assert "Bash(npx *@latest*)" in cfg["permissions"]["deny"]


def test_mcp_server_stays_off_and_uses_the_pinned_local_entry():
    mcp = json.loads((ROOT / ".mcp.json").read_text())["mcpServers"]["claude-flow"]
    assert mcp["autoStart"] is False
    assert mcp["args"][0] == "node_modules/ruflo/bin/ruflo.js"
    assert mcp["env"]["CLAUDE_FLOW_AUTO_UPDATE"] == "false"
