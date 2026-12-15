"""Container configuration: secrets from a mounted directory (never generated there), DB host/port and Ollama URL overrides."""
import importlib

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
