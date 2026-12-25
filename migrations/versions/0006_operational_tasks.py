"""operational tasks: grants, tasks and their history

Nonclinical coordination records only. The runtime role gets its privileges from the default privileges set in 0003, and then loses
UPDATE, DELETE and TRUNCATE on task_events, so history can be added and read but not rewritten. It keeps DELETE on tasks because a reseed
replaces the synthetic world (identifiers are reused), and the events of a deleted task go with it by the cascading foreign key.

Downgrade drops the three tables and everything recorded in them.

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

from pharmacortex.api.settings import APP_ROLE

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _user(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.Integer, sa.ForeignKey("users.id"), nullable=nullable)


def upgrade() -> None:
    op.create_table("task_grants",
                    sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
                    sa.Column("location_id", sa.String(16), primary_key=True),
                    sa.Column("supervisor", sa.Boolean, server_default=sa.false(), nullable=False))
    op.create_table("tasks",
                    sa.Column("id", sa.Integer, primary_key=True),
                    sa.Column("location_id", sa.String(16), sa.ForeignKey("locations.location_id"), nullable=False),
                    sa.Column("med_id", sa.String(16), sa.ForeignKey("medications.med_id"), nullable=True),
                    sa.Column("kind", sa.String(24), nullable=False),
                    sa.Column("priority", sa.String(8), nullable=False),
                    sa.Column("title", sa.String(120), nullable=False),
                    sa.Column("state", sa.String(16), nullable=False),
                    _user("owner_id"),
                    sa.Column("due_date", sa.Date, nullable=True),
                    sa.Column("recommendation_id", sa.Integer, sa.ForeignKey("recommendations.id"), nullable=True),
                    sa.Column("po_id", sa.String(16), sa.ForeignKey("purchase_orders.po_id"), nullable=True),
                    sa.Column("source_data_date", sa.Date, nullable=True),
                    sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True),
                    _user("escalated_by"),
                    sa.Column("escalation_reason", sa.String(500), nullable=True),
                    sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
                    _user("acknowledged_by"),
                    _user("created_by", nullable=False),
                    _now("created_at"),
                    _now("updated_at"),
                    sa.Column("request_id", sa.String(64), nullable=False),
                    sa.Column("request_hash", sa.String(64), nullable=False),
                    sa.Column("version", sa.Integer, nullable=False),
                    sa.UniqueConstraint("created_by", "request_id", name="uq_task_request"),
                    sa.CheckConstraint("state in ('open','in_progress','done','cancelled')", name="ck_task_state"),
                    sa.CheckConstraint("priority in ('normal','high','urgent')", name="ck_task_priority"),
                    sa.CheckConstraint("kind in ('restock','supply_shortage','inventory_discrepancy','equipment','supplier_followup','expiry_review','other')", name="ck_task_kind"),
                    sa.CheckConstraint("length(trim(title)) >= 3", name="ck_task_title"),
                    sa.CheckConstraint("state <> 'in_progress' or owner_id is not null", name="ck_task_owner"),
                    sa.CheckConstraint("recommendation_id is null or po_id is null", name="ck_task_one_source"),
                    sa.CheckConstraint("(escalated_at is null) = (escalated_by is null) and (escalated_at is null) = (escalation_reason is null)", name="ck_task_escalation"),
                    sa.CheckConstraint("(acknowledged_at is null) = (acknowledged_by is null) and (acknowledged_at is null or escalated_at is not null)", name="ck_task_ack"))
    op.create_index("ix_tasks_location_state", "tasks", ["location_id", "state"])
    for column in ("owner_id", "med_id", "recommendation_id", "po_id"):       # the last three are checked when a reseed deletes their parents
        op.create_index(f"ix_tasks_{column}", "tasks", [column])
    op.create_table("task_events",
                    sa.Column("id", sa.BigInteger, primary_key=True),
                    sa.Column("task_id", sa.Integer, sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
                    _now("at"),
                    _user("actor_id", nullable=False),
                    sa.Column("action", sa.String(16), nullable=False),
                    sa.Column("from_state", sa.String(16), nullable=True),
                    sa.Column("to_state", sa.String(16), nullable=False),
                    _user("owner_id"),
                    sa.Column("note", sa.String(500), nullable=True),
                    sa.Column("changes", sa.String(200), nullable=True))
    op.create_index("ix_task_events_task_id", "task_events", ["task_id"])
    if not APP_ROLE.replace("_", "").isalnum():
        raise ValueError(f"invalid role name {APP_ROLE!r}")
    op.execute(f'revoke update, delete, truncate on task_events from "{APP_ROLE}"')


def downgrade() -> None:
    op.drop_table("task_events")
    op.drop_table("tasks")
    op.drop_table("task_grants")
