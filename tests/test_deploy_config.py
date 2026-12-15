"""Static checks of the Compose deployment's database roles (the running stack is verified separately, docs/deployment.md).
The official postgres image makes POSTGRES_USER a superuser, so the application must never be that user."""
import re
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
COMPOSE = (DEPLOY / "compose.yaml").read_text()


def service(name: str) -> str:
    m = re.search(rf"^  {name}:\n(.*?)(?=^  \w[\w-]*:\n|^\S)", COMPOSE, re.M | re.S)
    assert m, name
    return m.group(1)


def test_the_bootstrap_superuser_is_not_the_application_role():
    db = service("db")
    assert re.search(r"POSTGRES_USER: pharmacortex_admin\b", db)
    assert "POSTGRES_PASSWORD_FILE: /run/secrets/db_admin_password" in db
    assert "pg_isready -U pharmacortex_admin" in db


def test_the_api_has_only_the_application_password():
    api = service("api")
    assert re.search(r"secrets: \[db_app_password, jwt_secret\]", api)
    assert "db_admin_password" not in api


def test_init_script_creates_separate_owner_and_runtime_roles():
    db = service("db")
    assert "./initdb:/docker-entrypoint-initdb.d:ro" in db
    assert re.search(r"secrets: \[db_admin_password, db_owner_password, db_app_password\]", db)
    sh = (DEPLOY / "initdb" / "10-roles.sh").read_text()
    assert "/run/secrets/db_owner_password" in sh and "/run/secrets/db_app_password" in sh and "-f" in sh and "roles.psql" in sh
    sql = (DEPLOY / "initdb" / "roles.psql").read_text()
    for role in ("pharmacortex_owner", "pharmacortex_app"):
        assert re.search(rf"alter role {role} login nosuperuser nocreatedb nocreaterole noreplication nobypassrls password :'\w+'", sql)
    assert "reassign owned by pharmacortex_app to pharmacortex_owner" in sql
    assert re.search(r'alter database :"db" owner to pharmacortex_owner', sql)
    assert "revoke create on schema public from public" in sql


def test_migrations_run_in_their_own_one_shot_service_with_the_owner_password():
    mig = service("migrate")
    assert re.search(r"secrets: \[db_owner_password\]", mig)
    assert '"alembic", "upgrade", "head"' in mig
    assert "ports" not in mig and "networks: [backend]" in mig
    api = service("api")
    assert "db_owner_password" not in api
    assert re.search(r"migrate:\n\s+condition: service_completed_successfully", api)
    assert "alembic" not in (DEPLOY / "entrypoint.sh").read_text()


def test_macos_override_only_points_the_api_at_the_host_loopback_model():
    mac = (DEPLOY / "compose.macos.yaml").read_text()
    body = "\n".join(line for line in mac.splitlines() if not line.lstrip().startswith("#"))
    assert "PHARMACORTEX_OLLAMA_URL: http://host.docker.internal:11437" in body
    assert "ports" not in body and "profiles" not in body and "privileged" not in body
