"""recorded discrepancy resolutions: a supervisor's attestation about a completed investigation

Append-only for the runtime role: a correction is a new row that names the one it replaces. Rows go only with their task (reseed). Nothing here touches stock.

Downgrade drops the table and everything recorded in it. The "resolve" entries in task history and the audit log stay, as history does; after a later upgrade
they describe resolutions the table no longer holds.

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op

from pharmacortex.api.settings import APP_ROLE

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("discrepancy_resolutions",
                    sa.Column("id", sa.Integer, primary_key=True),
                    sa.Column("task_id", sa.Integer, sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
                    sa.Column("task_version", sa.Integer, nullable=False),
                    sa.Column("outcome", sa.String(24), nullable=False),
                    sa.Column("note", sa.String(500), nullable=False),
                    sa.Column("evidence_ref", sa.String(120), nullable=True),
                    sa.Column("recorded_on_hand", sa.Integer, nullable=True),
                    sa.Column("recorded_as_of", sa.Date, nullable=True),
                    sa.Column("supersedes", sa.Integer, nullable=True),
                    sa.Column("recorded_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
                    sa.Column("request_id", sa.String(64), nullable=False),
                    sa.Column("request_hash", sa.String(64), nullable=False),
                    sa.UniqueConstraint("recorded_by", "request_id", name="uq_resolution_request"),
                    sa.UniqueConstraint("supersedes", name="uq_resolution_supersedes"),
                    sa.UniqueConstraint("id", "task_id", name="uq_resolution_task"),       # so that a replacement can only name a resolution of the same task
                    sa.ForeignKeyConstraint(["supersedes", "task_id"], ["discrepancy_resolutions.id", "discrepancy_resolutions.task_id"],
                                            name="fk_resolution_supersedes", ondelete="CASCADE"),
                    sa.CheckConstraint("outcome in ('no_discrepancy','record_error_found','correction_attested','inconclusive')", name="ck_resolution_outcome"),
                    sa.CheckConstraint("length(trim(note)) >= 3", name="ck_resolution_note"),
                    sa.CheckConstraint("outcome <> 'correction_attested' or evidence_ref is not null", name="ck_resolution_evidence"))
    op.create_index("ix_discrepancy_resolutions_task", "discrepancy_resolutions", ["task_id", "id"])
    if not APP_ROLE.replace("_", "").isalnum():
        raise ValueError(f"invalid role name {APP_ROLE!r}")
    op.execute(f'revoke update, delete, truncate on discrepancy_resolutions from "{APP_ROLE}"')


def downgrade() -> None:
    op.drop_table("discrepancy_resolutions")
