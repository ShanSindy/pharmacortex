"""Backup/restore against the real project-local PostgreSQL: dump the test database, restore it into a NEW database,
compare row counts, then drop the scratch database. Restoring over an existing database must be refused."""
import os
import uuid

import pytest

# The backup tool drives the project-local PostgreSQL binaries (tools/dev_db.py); an external test database (CI) has none.
pytestmark = pytest.mark.skipif(bool(os.environ.get("PHARMACORTEX_TEST_DATABASE_URL")),
                                reason="backup/restore needs the project-local PostgreSQL from tools/dev_db.py")


def counts(dev_db, db):
    env = dev_db.pg_env(dev_db.secret("pg_superuser.pw"))
    q = ("select (select count(*) from medications), (select count(*) from demand_daily), (select count(*) from lots), "
         "(select count(*) from users), (select count(*) from audit_log)")
    return dev_db.run("psql", "-h", "127.0.0.1", "-p", str(dev_db.PORT), "-U", "pharmacortex_admin", "-d", db, "-t", "-A", "-c", q, env=env).stdout.strip()


def test_backup_restores_into_a_new_database_with_identical_counts(client, tmp_path):
    import dev_db
    source = dev_db.test_database_name()
    dump = dev_db.backup(source, tmp_path / "t.dump")
    assert dump.exists() and dump.stat().st_size > 0
    target = f"pharmacortex_restore_check_{uuid.uuid4().hex[:8]}"   # unique, so concurrent sessions cannot collide
    try:
        dev_db.restore(dump, target)
        assert counts(dev_db, target) == counts(dev_db, source)
    finally:
        dev_db.drop_database(target)


def test_restore_refuses_to_overwrite_an_existing_database(client, tmp_path):
    import dev_db
    source = dev_db.test_database_name()
    dump = dev_db.backup(source, tmp_path / "t.dump")
    with pytest.raises(SystemExit):
        dev_db.restore(dump, source)
    with pytest.raises(SystemExit):
        dev_db.drop_database("pharmacortex")   # the live database is never dropped by this tool
