"""Index immutable investment results stored by the workflow worker."""

from alembic import op

revision = "0014_investment_history"
down_revision = "0013_review_replay"


def upgrade():
    op.execute("""
        CREATE INDEX workflow_investment_result ON workflow_steps(workflow_id,name)
        WHERE state='SUCCEEDED' AND result->>'kind'='investment_analysis'
    """)


def downgrade():
    op.execute("DROP INDEX workflow_investment_result")
