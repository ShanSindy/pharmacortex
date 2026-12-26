"""tools/demo.py: the demonstration lives in its own database and never decides to overwrite something it did not make."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import demo as tool  # noqa: E402
import dev_db  # noqa: E402

from pharmacortex.demo import PEOPLE  # noqa: E402


def test_the_demonstration_has_a_database_and_a_password_file_of_its_own():
    assert tool.DB != dev_db.DB and not dev_db.is_test_database(tool.DB)
    assert tool.HOME.parts[-2:] == (".local", "demo")


def test_an_empty_database_is_loaded_and_a_loaded_one_is_served_as_it_is():
    assert tool.decide(set()) == "load"
    assert tool.decide(set(PEOPLE)) == "serve"
    assert tool.decide(set(PEOPLE) | {"someone_added_while_looking_around"}) == "serve"


def test_anything_else_is_refused_rather_than_seeded_over():
    for users in ({"alice"}, {"demo_admin"}):
        with pytest.raises(SystemExit, match="reset"):
            tool.decide(users)


def test_a_deployment_shell_is_refused_before_anything_is_touched(monkeypatch):
    monkeypatch.setenv("PHARMACORTEX_SECRETS_DIR", "/run/secrets")
    monkeypatch.setattr(dev_db, "start", lambda: pytest.fail("nothing may be started"))
    for argv in (["start"], ["reset"]):
        with pytest.raises(SystemExit, match="deployment"):
            tool.main(argv)


def test_reset_drops_only_the_demonstration_database_and_its_password_file(monkeypatch, tmp_path):
    dropped = []
    monkeypatch.delenv("PHARMACORTEX_SECRETS_DIR", raising=False)
    monkeypatch.setattr(dev_db, "start", lambda: None)
    monkeypatch.setattr(dev_db, "drop_database", dropped.append)
    monkeypatch.setattr(tool, "HOME", tmp_path)
    (tmp_path / "demo_scenario_users.json").write_text("{}")
    (tmp_path / "keep.txt").write_text("x")
    tool.main(["reset"])
    assert dropped == [tool.DB] and [p.name for p in tmp_path.iterdir()] == ["keep.txt"]
