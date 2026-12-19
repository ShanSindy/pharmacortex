"""at most one active model version per model name

The promotion and rollback endpoints already serialize on the model name (api/main.py `lock_family`). This partial unique index is the
database-level backstop for anything that bypasses them: a second `active` row with the same `name` is rejected by PostgreSQL.
Other names, and candidate / retired / rejected rows, are unaffected.

Upgrade refuses to run if any name already has more than one active version, and lists them. It never changes data: decide which
version stays active (for example by promoting or rolling back through the API) and run the migration again. The check and the index
run in one transaction; CREATE UNIQUE INDEX takes a SHARE lock on `model_versions` for the duration of the build (a table of a few rows),
so concurrent writes wait briefly. CONCURRENTLY is not used because it cannot run inside the migration transaction.

Downgrade drops the index; no data is touched.

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    dups = op.get_bind().execute(sa.text(
        "select name, count(*) as n, array_agg(id order by id) as ids from model_versions where status = 'active' group by name having count(*) > 1 order by name")).all()
    if dups:
        listing = "; ".join(f"{r.name!r}: ids {list(r.ids)}" for r in dups)
        raise RuntimeError(f"cannot enforce one active version per model name: duplicates exist ({listing}). No data was changed. "
                           "Retire all but one version of each name (promote or roll back through the API), then run the migration again.")
    op.create_index("uq_model_one_active", "model_versions", ["name"], unique=True, postgresql_where=sa.text("status = 'active'"))


def downgrade() -> None:
    op.drop_index("uq_model_one_active", table_name="model_versions")
