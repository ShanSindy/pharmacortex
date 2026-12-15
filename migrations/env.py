from alembic import context
from sqlalchemy import create_engine, text

from pharmacortex.api.models import Base
from pharmacortex.api.settings import APP_ROLE, migration_database_url

target_metadata = Base.metadata


def run_migrations_online() -> None:
    engine = create_engine(context.get_x_argument(as_dictionary=True).get("url") or migration_database_url())
    with engine.connect() as connection:
        # The runtime role must never own the schema: owning a table would let it disable the audit log's triggers.
        if connection.execute(text("select current_user")).scalar_one() == APP_ROLE:
            raise SystemExit(f"migrations must run as the schema owner (pharmacortex_owner), not the runtime role {APP_ROLE!r}; "
                             "set PHARMACORTEX_MIGRATION_DATABASE_URL (docs/operations.md)")
        connection.commit()   # end the check's implicit transaction so Alembic's own transaction commits the migration
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
