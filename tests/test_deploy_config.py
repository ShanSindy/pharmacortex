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


def test_init_script_creates_a_non_superuser_application_role_that_owns_only_its_database():
    db = service("db")
    assert "./initdb:/docker-entrypoint-initdb.d:ro" in db
    sql = (DEPLOY / "initdb" / "10-app-role.sh").read_text()
    assert re.search(r"create role pharmacortex_app login nosuperuser nocreatedb nocreaterole noreplication nobypassrls password :'pw'", sql)
    assert "alter database pharmacortex owner to pharmacortex_app" in sql
    assert "/run/secrets/db_app_password" in sql



def test_macos_override_only_points_the_api_at_the_host_loopback_model():
    mac = (DEPLOY / "compose.macos.yaml").read_text()
    body = "\n".join(line for line in mac.splitlines() if not line.lstrip().startswith("#"))
    assert "PHARMACORTEX_OLLAMA_URL: http://host.docker.internal:11437" in body
    assert "ports" not in body and "profiles" not in body and "privileged" not in body
