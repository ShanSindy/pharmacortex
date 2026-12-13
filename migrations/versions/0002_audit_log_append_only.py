"""make audit_log append-only at the database level

Rows can be inserted but never updated, deleted or truncated, whichever role connects (including the application role
that owns the table). A table owner or superuser could still drop or disable the triggers; removing that ability needs a
separate migration role (see docs/security-review.md).

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        create function audit_log_append_only() returns trigger language plpgsql as $$
        begin
            raise exception 'audit_log is append-only (% refused)', tg_op using errcode = 'insufficient_privilege';
        end $$
    """)
    op.execute("create trigger audit_log_no_update_delete before update or delete on audit_log "
               "for each row execute function audit_log_append_only()")
    op.execute("create trigger audit_log_no_truncate before truncate on audit_log "
               "for each statement execute function audit_log_append_only()")


def downgrade() -> None:
    op.execute("drop trigger if exists audit_log_no_truncate on audit_log")
    op.execute("drop trigger if exists audit_log_no_update_delete on audit_log")
    op.execute("drop function if exists audit_log_append_only()")
