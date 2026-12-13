from alembic import context
from sqlalchemy import create_engine

from pharmacortex.api.models import Base
from pharmacortex.api.settings import database_url

target_metadata = Base.metadata


def run_migrations_online() -> None:
    engine = create_engine(context.get_x_argument(as_dictionary=True).get("url") or database_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
