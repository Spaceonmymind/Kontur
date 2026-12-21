"""Separate delivery fencing from execution attempts."""
from alembic import op

revision = "0011_workflow_polling"
down_revision = "0010_workflow_immutability"


def upgrade():
    op.execute("""
    ALTER TABLE workflow_steps ADD COLUMN delivery bigint NOT NULL DEFAULT 0;
    ALTER TABLE workflow_steps ADD COLUMN polling boolean NOT NULL DEFAULT false;
    GRANT UPDATE(delivery,polling) ON workflow_steps TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Preserve workflow leases")
