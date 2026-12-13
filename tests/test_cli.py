"""Operator CLI against the real test database. Passwords come from the environment and are never printed."""
import json
import sys

import pytest
from sqlalchemy import func, select

from pharmacortex import cli


def run_cli(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["pharmacortex", *argv])
    cli.main()


def test_create_user_hashes_the_password_from_the_environment_and_never_prints_it(client, monkeypatch, capsys):
    from pharmacortex.api import db, security
    from pharmacortex.api import models as m
    monkeypatch.setenv("PHARMACORTEX_NEW_PASSWORD", "cli-test-password-987")
    run_cli(monkeypatch, "create-user", "cli_user", "analyst")
    out = capsys.readouterr().out
    assert "created cli_user analyst" in out and "cli-test-password-987" not in out
    with db.session() as s:
        u = s.scalar(select(m.User).where(m.User.username == "cli_user"))
        assert u.role == "analyst" and u.password_hash != "cli-test-password-987"
        assert security.verify_password("cli-test-password-987", u.password_hash)
    with pytest.raises(SystemExit, match="user exists"):
        run_cli(monkeypatch, "create-user", "cli_user", "viewer")


def test_create_user_rejects_unknown_roles(client, monkeypatch):
    monkeypatch.setenv("PHARMACORTEX_NEW_PASSWORD", "x" * 16)
    with pytest.raises(SystemExit):
        run_cli(monkeypatch, "create-user", "someone", "superuser")


def test_seed_imports_the_synthetic_dataset(client, monkeypatch, capsys):
    """Same parameters as the session fixture, so the shared test data is unchanged."""
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        before = s.scalar(select(func.count()).select_from(m.DemandDaily))
        s.execute(m.DemandDaily.__table__.delete())   # prove the seed re-imports rather than leaving rows in place
        s.commit()
    run_cli(monkeypatch, "seed", "--seed", "5", "--meds", "6", "--days", "300", "--slow-movers", "2")
    assert "imported" in capsys.readouterr().out
    with db.session() as s:
        assert s.scalar(select(func.count()).select_from(m.Medication)) == 6 + 2   # regular + slow movers
        assert s.scalar(select(func.count()).select_from(m.DemandDaily)) == before > 0
        assert s.scalar(select(func.count()).select_from(m.User)) >= 3   # users survive a re-seed


def test_train_model_writes_the_json_config(monkeypatch, tmp_path, capsys):
    from pharmacortex import lifecycle
    seen = {}

    def fake_train(datasets, seeds):
        seen["seeds"] = seeds
        return {"fingerprint": "abc", "metrics": {"test_WAPE": 0.1}, "routes": {}}
    monkeypatch.setattr(lifecycle, "train_router", fake_train)
    monkeypatch.setattr(cli, "generate", lambda **kw: kw)
    out = tmp_path / "router.json"
    run_cli(monkeypatch, "train-model", "--seeds", "3,4", "--out", str(out))
    assert seen["seeds"] == [3, 4]
    assert json.loads(out.read_text())["fingerprint"] == "abc"
    assert '"fingerprint": "abc"' in capsys.readouterr().out
