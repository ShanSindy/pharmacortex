"""tools/demo.py: the demonstration lives in its own database and never decides to overwrite something it did not make."""
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import demo as tool  # noqa: E402
import dev_db  # noqa: E402

from pharmacortex.demo import PEOPLE  # noqa: E402


def test_the_demonstration_has_a_database_and_a_password_file_of_its_own():
    assert tool.DB != dev_db.DB and not dev_db.is_test_database(tool.DB)
    assert tool.HOME.parts[-2:] == (".local", "demo")


def test_an_empty_database_is_loaded_and_a_completely_loaded_one_is_served_as_it_is():
    assert tool.decide(set(), loaded=False) == "load"
    assert tool.decide(set(PEOPLE), loaded=True) == "serve"
    assert tool.decide(set(PEOPLE) | {"someone_added_while_looking_around"}, loaded=True) == "serve"


def test_anything_else_is_refused_rather_than_seeded_over():
    for users, loaded in (({"alice"}, False), ({"demo_admin"}, False), (set(PEOPLE), False)):     # the last: killed after the accounts, before the work
        with pytest.raises(SystemExit, match="reset"):
            tool.decide(users, loaded)


def test_the_name_is_not_one_another_walkthrough_uses():
    docs = (Path(__file__).resolve().parents[1] / "docs" / "owner-acceptance-walkthrough.md").read_text(encoding="utf-8")
    assert f"'{tool.DB}'" not in docs


def test_a_deployment_shell_is_refused_before_anything_is_touched(monkeypatch):
    monkeypatch.setenv("PHARMACORTEX_SECRETS_DIR", "/run/secrets")
    monkeypatch.setattr(dev_db, "start", lambda: pytest.fail("nothing may be started"))
    for argv in (["start"], ["reset"]):
        with pytest.raises(SystemExit, match="deployment"):
            tool.main(argv)


@pytest.mark.parametrize("name", ["PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"])
def test_settings_that_could_redirect_the_connection_are_refused_before_anything_is_touched(monkeypatch, name):
    monkeypatch.delenv("PHARMACORTEX_SECRETS_DIR", raising=False)
    monkeypatch.setenv(name, "elsewhere")
    monkeypatch.setattr(dev_db, "start", lambda: pytest.fail("nothing may be started"))
    for argv in (["start"], ["reset"]):
        with pytest.raises(SystemExit, match=name):
            tool.main(argv)


def test_a_port_in_use_is_refused_before_anything_is_touched(monkeypatch):
    monkeypatch.delenv("PHARMACORTEX_SECRETS_DIR", raising=False)
    monkeypatch.setattr(dev_db, "start", lambda: pytest.fail("nothing may be started"))
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        for argv in (["start"], ["reset"]):
            with pytest.raises(SystemExit, match="in use"):
                tool.main([*argv, "--port", str(other.getsockname()[1])])


def test_a_database_that_cannot_be_dropped_keeps_its_password_file(monkeypatch, tmp_path):
    def busy(name):
        raise subprocess.CalledProcessError(1, "psql", stderr="database is being accessed by other users")

    monkeypatch.delenv("PHARMACORTEX_SECRETS_DIR", raising=False)
    monkeypatch.setattr(dev_db, "start", lambda: None)
    monkeypatch.setattr(dev_db, "drop_database", busy)
    monkeypatch.setattr(tool, "HOME", tmp_path)
    (tmp_path / "demo_scenario_users.json").write_text("{}")
    with pytest.raises(SystemExit, match="stop the demonstration server"):
        tool.main(["reset", "--port", "0"])
    assert (tmp_path / "demo_scenario_users.json").is_file()


def test_reset_drops_only_the_demonstration_database_and_its_password_file(monkeypatch, tmp_path):
    dropped = []
    monkeypatch.delenv("PHARMACORTEX_SECRETS_DIR", raising=False)
    monkeypatch.setattr(dev_db, "start", lambda: None)
    monkeypatch.setattr(dev_db, "drop_database", dropped.append)
    monkeypatch.setattr(tool, "HOME", tmp_path)
    (tmp_path / "demo_scenario_users.json").write_text("{}")
    (tmp_path / "keep.txt").write_text("x")
    tool.main(["reset", "--port", "0"])
    assert dropped == [tool.DB] and [p.name for p in tmp_path.iterdir()] == ["keep.txt"]


@pytest.fixture()
def empty(client, monkeypatch):
    """No work, team or demonstration account in the test database; the suite's own accounts are not counted. Seeding is recorded, not run."""
    from pharmacortex import demo
    from pharmacortex.api import db

    def wipe():
        with db.session() as s:
            for table in ("handoffs", "tasks", "task_grants"):
                s.execute(text(f"delete from {table}"))
            s.execute(text("delete from users where username like 'demo\\_%'"))
            s.commit()

    real = demo._accounts
    monkeypatch.setattr(demo, "_accounts", lambda s: [u for u in real(s) if u.startswith("demo_")])
    wipe()
    yield
    wipe()


def test_setting_up_seeds_once_then_serves_and_refuses_a_load_that_never_finished(empty, monkeypatch, tmp_path):
    from pharmacortex.api import db
    seeds = []
    monkeypatch.setattr(tool, "HOME", tmp_path)
    (tmp_path / "demo_scenario_users.json").write_text("left by a run killed before it made any account")
    tool.set_up(lambda *args: seeds.append(args))
    assert seeds == [("pharmacortex.cli", "seed")]
    tool.set_up(lambda *args: seeds.append(args))
    assert len(seeds) == 1
    with db.session() as s:                    # as after a process killed while adding work: accounts, but no record of a finished load
        s.execute(text("update users set created_at = now() + interval '1 minute' where username like 'demo\\_%'"))
        s.commit()
    with pytest.raises(SystemExit, match="reset"):
        tool.set_up(lambda *args: seeds.append(args))
    assert len(seeds) == 1


def test_a_second_start_waits_its_turn_instead_of_seeding_over_the_first(empty, monkeypatch, tmp_path):
    from pharmacortex.api import db
    monkeypatch.setattr(tool, "HOME", tmp_path)
    refused = []

    def while_the_first_is_seeding(*args):
        with pytest.raises(SystemExit, match="another start"):
            tool.set_up(lambda *a: pytest.fail("the second start must not seed"))
        refused.append(True)

    tool.set_up(while_the_first_is_seeding)
    assert refused == [True]
    with db.session() as s:
        assert s.scalar(text("select count(*) from pg_locks where locktype = 'advisory' and database = (select oid from pg_database where datname = current_database())")) == 0
