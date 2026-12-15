"""separate the schema owner from the runtime role

Migrations run as the schema owner (pharmacortex_owner). The runtime role (pharmacortex_app)
owns nothing and gets only data privileges: it can read and write operational tables, only SELECT and INSERT on
audit_log, and only SELECT on alembic_version. Because it does not own audit_log it can neither disable nor drop the
append-only triggers from 0002; those triggers still bind the owner. Default privileges cover tables added later.
Provision the roles first (tools/db_roles.py, deploy/initdb/roles.psql).

Downgrade removes the runtime role's privileges; it does not return ownership to the runtime role (the owner cannot give its objects
away to a role it is not a member of). Below 0003 the runtime role therefore has no access until an administrator restores the old
single-role layout; downgrading is meant for tests and rebuilds, not production.

Revision ID: 0003
Revises: 0002
"""
from alembic import op

from pharmacortex.api.settings import APP_ROLE

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def _q(name: str) -> str:
    if not name.replace("_", "").isalnum():
        raise ValueError(f"invalid role name {name!r}")
    return f'"{name}"'


def upgrade() -> None:
    app = _q(APP_ROLE)
    op.execute(f"grant select, insert, update, delete on all tables in schema public to {app}")
    op.execute(f"revoke insert, update, delete, truncate on alembic_version from {app}")
    op.execute(f"revoke update, delete, truncate, references, trigger on audit_log from {app}")
    op.execute(f"grant usage, select on all sequences in schema public to {app}")
    op.execute(f"alter default privileges in schema public grant select, insert, update, delete on tables to {app}")
    op.execute(f"alter default privileges in schema public grant usage, select on sequences to {app}")


def downgrade() -> None:
    app = _q(APP_ROLE)
    op.execute(f"alter default privileges in schema public revoke usage, select on sequences from {app}")
    op.execute(f"alter default privileges in schema public revoke select, insert, update, delete on tables from {app}")
    op.execute(f"revoke all on all sequences in schema public from {app}")
    op.execute(f"revoke all on all tables in schema public from {app}")
