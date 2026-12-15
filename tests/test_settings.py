"""Container configuration: secrets from a mounted directory (never generated there), DB host/port and Ollama URL overrides."""
import importlib
import stat
import sys

import pytest

from pharmacortex.api import settings


@pytest.fixture
def fresh(monkeypatch):
    for k in ("PHARMACORTEX_DATABASE_URL", "PHARMACORTEX_MIGRATION_DATABASE_URL", "PHARMACORTEX_JWT_SECRET"):
        monkeypatch.delenv(k, raising=False)
    settings.database_url.cache_clear(); settings.jwt_secret.cache_clear()
    yield monkeypatch
    settings.database_url.cache_clear(); settings.jwt_secret.cache_clear()


def test_secrets_dir_and_db_host_overrides_build_the_url(fresh, tmp_path):
    (tmp_path / "db_app_password").write_text("pw-1\n"); (tmp_path / "jwt_secret").write_text("j" * 40)
    fresh.setenv("PHARMACORTEX_SECRETS_DIR", str(tmp_path)); fresh.setenv("PHARMACORTEX_DB_HOST", "db"); fresh.setenv("PHARMACORTEX_DB_PORT", "5432")
    assert settings.database_url() == "postgresql+psycopg://pharmacortex_app:pw-1@db:5432/pharmacortex"
    assert settings.jwt_secret() == "j" * 40


def test_migrations_use_the_separate_schema_owner_role(fresh, tmp_path):
    (tmp_path / "db_owner_password").write_text("own/er pw\n")
    fresh.setenv("PHARMACORTEX_SECRETS_DIR", str(tmp_path)); fresh.setenv("PHARMACORTEX_DB_HOST", "db"); fresh.setenv("PHARMACORTEX_DB_PORT", "5432")
    assert settings.migration_database_url() == "postgresql+psycopg://pharmacortex_owner:own%2Fer%20pw@db:5432/pharmacortex"
    fresh.setenv("PHARMACORTEX_MIGRATION_DATABASE_URL", "postgresql://o:p@h:1/d")
    assert settings.migration_database_url() == "postgresql+psycopg://o:p@h:1/d"


def test_a_missing_secret_in_a_mounted_dir_is_an_error_not_a_generated_value(fresh, tmp_path):
    fresh.setenv("PHARMACORTEX_SECRETS_DIR", str(tmp_path))
    with pytest.raises(RuntimeError):
        settings.jwt_secret()
    assert not (tmp_path / "jwt_secret").exists()


def test_ollama_url_is_configurable(monkeypatch):
    from pharmacortex import llm
    monkeypatch.setenv("PHARMACORTEX_OLLAMA_URL", "http://ollama:11434")
    try:
        assert importlib.reload(llm).HOST == "http://ollama:11434"
    finally:
        monkeypatch.delenv("PHARMACORTEX_OLLAMA_URL"); importlib.reload(llm)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits; Windows relies on the user-profile ACL")
def test_generated_secrets_are_private_to_the_owner(tmp_path):
    folder = tmp_path / "secrets"
    value = settings.private_secret(folder, "jwt_secret", 32)
    assert len(value) >= 32
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "jwt_secret").stat().st_mode) == 0o600
    assert settings.private_secret(folder, "jwt_secret", 32) == value  # stable once generated


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits; Windows relies on the user-profile ACL")
def test_an_existing_world_readable_secret_is_tightened_not_regenerated(tmp_path):
    folder = tmp_path / "secrets"
    folder.mkdir(mode=0o755)
    f = folder / "db_app_password"
    f.write_text("kept-value\n")
    f.chmod(0o644)
    assert settings.private_secret(folder, "db_app_password", 24) == "kept-value"
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_dev_db_tool_uses_the_private_secret_helper(tmp_path, monkeypatch):
    sys.path.insert(0, str(settings.ROOT / "tools"))
    import dev_db
    monkeypatch.setattr(dev_db, "SECRETS", tmp_path / "s")
    v = dev_db.secret("pg_superuser.pw")
    assert v and (tmp_path / "s" / "pg_superuser.pw").read_text().strip() == v
    if sys.platform != "win32":
        assert stat.S_IMODE((tmp_path / "s" / "pg_superuser.pw").stat().st_mode) == 0o600


def test_an_empty_secret_file_is_never_returned(tmp_path):
    folder = tmp_path / "secrets"
    folder.mkdir()
    (folder / "jwt_secret").write_text("")  # e.g. a crash between create and write in an older version
    value = settings.private_secret(folder, "jwt_secret", 32)
    assert len(value) >= 32 and (folder / "jwt_secret").read_text().strip() == value


def test_concurrent_first_use_yields_one_complete_secret(tmp_path):
    import threading
    folder, seen = tmp_path / "secrets", []
    threads = [threading.Thread(target=lambda: seen.append(settings.private_secret(folder, "db_app_password", 24))) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(seen)) == 1 and len(seen[0]) >= 24
    assert [p.name for p in folder.iterdir()] == ["db_app_password"]  # no temporary files left behind
