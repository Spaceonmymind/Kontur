"""Append-only AI configuration versions."""

from alembic import op

revision = "0007_ai_config"
down_revision = "0006_ai"


def upgrade():
    op.execute("""
    CREATE TABLE ai_configuration (
      kind text NOT NULL CHECK(kind IN ('catalog','prompt','role','budget')),
      name varchar(120) NOT NULL,
      version integer NOT NULL CHECK(version>0),
      body jsonb NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(kind,name,version)
    );
    GRANT SELECT, INSERT ON ai_configuration TO kontur_app;
    CREATE INDEX ai_calls_route_time ON ai_calls(model,route,created_at DESC);
    """)


def downgrade():
    raise RuntimeError("Preserve configuration history")
