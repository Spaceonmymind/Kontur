"""Idempotency for retrying version creation."""
from alembic import op

revision = '0003_version_idempotency'
down_revision = '0002_f05_entities'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
    CREATE TABLE version_requests (
      project_id uuid NOT NULL REFERENCES projects(id),
      request_key uuid NOT NULL,
      project_revision integer NOT NULL CHECK (project_revision > 0),
      version_id uuid NOT NULL REFERENCES project_versions(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (project_id, request_key),
      UNIQUE (version_id)
    );
    GRANT SELECT, INSERT ON version_requests TO kontur_app;
    ''')


def downgrade():
    raise RuntimeError('Destructive downgrade is intentionally disabled; restore a verified backup')
