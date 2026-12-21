"""Assign durable AI attempt order under the Gateway transaction lock."""
from alembic import op

revision = "0012_ai_attempt_order"
down_revision = "0011_workflow_polling"


def upgrade():
    op.execute("""
    SELECT pg_advisory_xact_lock(803111);
    CREATE SEQUENCE ai_attempt_order_seq;
    ALTER TABLE ai_calls ADD COLUMN attempt_order bigint;
    WITH historical AS MATERIALIZED (
      SELECT id,row_number() OVER (ORDER BY created_at,id) AS position FROM ai_calls
    )
    UPDATE ai_calls SET attempt_order=historical.position
    FROM historical WHERE historical.id=ai_calls.id;
    SELECT setval('ai_attempt_order_seq',COALESCE(max(attempt_order),1),count(*)>0) FROM ai_calls;
    ALTER TABLE ai_calls ALTER COLUMN attempt_order SET NOT NULL;
    ALTER TABLE ai_calls ALTER COLUMN attempt_order SET DEFAULT nextval('ai_attempt_order_seq');
    ALTER TABLE ai_calls ADD UNIQUE(attempt_order);
    GRANT USAGE ON SEQUENCE ai_attempt_order_seq TO kontur_app;
    CREATE INDEX ai_calls_route_order ON ai_calls(model,route,attempt_order DESC);
    """)


def downgrade():
    raise RuntimeError("Preserve recorded AI attempt order")
