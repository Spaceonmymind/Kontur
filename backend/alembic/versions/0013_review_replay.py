"""Preserve validated reviewer opinions across interrupted workflow delivery."""

from alembic import op

revision = "0013_review_replay"
down_revision = "0012_ai_attempt_order"


def upgrade():
    op.execute("""
    CREATE TABLE review_call_results (
      call_id varchar(100) PRIMARY KEY REFERENCES ai_calls(id),
      opinion jsonb NOT NULL CHECK (jsonb_typeof(opinion)='object')
    );
    GRANT SELECT, INSERT ON review_call_results TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Preserve independent review history")
