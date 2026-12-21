"""Persist research drafts and versioned intake answers outside immutable snapshots."""

from alembic import op

revision = "0016_project_input_drafts"
down_revision = "0015_exports"


def upgrade():
    op.execute("""
    CREATE TABLE project_input_drafts (
        project_id uuid NOT NULL,
        version_id uuid NOT NULL,
        section text NOT NULL CHECK (section IN ('assistant', 'finance')),
        scope text NOT NULL,
        revision integer NOT NULL CHECK (revision > 0),
        data jsonb NOT NULL CHECK (jsonb_typeof(data) = 'object'),
        PRIMARY KEY(project_id,version_id,section,scope),
        FOREIGN KEY(project_id,version_id) REFERENCES project_versions(project_id,id)
    );
    CREATE TABLE intake_run_context (
        workflow_id uuid PRIMARY KEY REFERENCES workflows(id),
        confirmed_keys jsonb NOT NULL CHECK (jsonb_typeof(confirmed_keys) = 'array')
    );
    GRANT SELECT, INSERT, UPDATE ON project_input_drafts TO kontur_app;
    GRANT SELECT, INSERT ON intake_run_context TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Preserve project input drafts")
