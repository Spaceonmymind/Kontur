"""Technical audit and immutable reservation identities for AI calls."""

from alembic import op

revision = "0006_ai"
down_revision = "0005_documents"


def upgrade():
    op.execute("""
      CREATE TABLE ai_calls(
        id varchar(100) PRIMARY KEY, fingerprint char(64) NOT NULL,
        model text NOT NULL, route text NOT NULL, tariff char(64) NOT NULL,
        project_key text NOT NULL, user_key text NOT NULL, workflow text NOT NULL,
        reserved numeric NOT NULL CHECK(reserved>0 AND reserved<=5),
        charged numeric CHECK(charged>=0),
        status text NOT NULL DEFAULT 'RUNNING' CHECK(status IN ('RUNNING','UNKNOWN','ERROR','INVALID','SUCCEEDED')),
        details jsonb, created_at timestamptz NOT NULL DEFAULT now());
      GRANT SELECT, INSERT ON ai_calls TO kontur_app;
      GRANT UPDATE(status,charged,details) ON ai_calls TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Preserve the spending ledger")
