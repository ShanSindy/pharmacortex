"""shift handoffs: an unchanging snapshot of unfinished tasks, acknowledged once

The runtime role gets its privileges from the default privileges set in 0003. UPDATE is then limited to the two acknowledgement columns, so a handoff cannot be
rewritten. It keeps DELETE because a reseed replaces the synthetic world.

Downgrade drops the table and everything recorded in it.

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op

from pharmacortex.api.settings import APP_ROLE

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("handoffs",
                    sa.Column("id", sa.Integer, primary_key=True),
                    sa.Column("location_id", sa.String(16), sa.ForeignKey("locations.location_id"), nullable=False),
                    sa.Column("note", sa.String(500), nullable=True),
                    sa.Column("items", sa.JSON, nullable=False),
                    sa.Column("omitted", sa.Integer, nullable=False),
                    sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
                    sa.Column("acknowledged_by", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
                    sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
                    sa.Column("request_id", sa.String(64), nullable=False),
                    sa.Column("request_hash", sa.String(64), nullable=False),
                    sa.UniqueConstraint("created_by", "request_id", name="uq_handoff_request"),
                    sa.CheckConstraint("(acknowledged_at is null) = (acknowledged_by is null)", name="ck_handoff_ack"),
                    sa.CheckConstraint("acknowledged_by is null or acknowledged_by <> created_by", name="ck_handoff_other_person"))
    op.create_index("ix_handoffs_location", "handoffs", ["location_id", "id"])
    if not APP_ROLE.replace("_", "").isalnum():
        raise ValueError(f"invalid role name {APP_ROLE!r}")
    op.execute(f'revoke update, truncate on handoffs from "{APP_ROLE}"')
    op.execute(f'grant update (acknowledged_by, acknowledged_at) on handoffs to "{APP_ROLE}"')


def downgrade() -> None:
    op.drop_table("handoffs")
