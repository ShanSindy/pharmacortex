"""per-source login-failure counters

One row per source (a normalized IP address, or the shared `overflow` / `unparsed` buckets) that has recently failed to log in. The application keeps the table
bounded (expired rows are deleted opportunistically; above a row cap new sources share `overflow`). The table holds no usernames and no passwords.
The runtime role gets its privileges from the default privileges set in 0003; nothing else changes.

Downgrade drops the table (counters are transient; no account state is touched).

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("auth_throttle",
                    sa.Column("source", sa.String(64), primary_key=True),
                    sa.Column("failures", sa.Integer, nullable=False),
                    sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True),
                    sa.CheckConstraint("failures >= 0", name="ck_auth_throttle_failures"))
    op.create_index("ix_auth_throttle_window_start", "auth_throttle", ["window_start"])


def downgrade() -> None:
    op.drop_index("ix_auth_throttle_window_start", table_name="auth_throttle")
    op.drop_table("auth_throttle")
