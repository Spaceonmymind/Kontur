"""Initial, immutable analysis preference. Existing projects default to full analysis."""

from alembic import op

revision = "0017_analysis_scope"
down_revision = "0016_project_input_drafts"


def upgrade():
    op.execute("""
        CREATE TABLE analysis_preferences (
          project_id uuid PRIMARY KEY REFERENCES projects(id),
          version_id uuid NOT NULL,
          intent jsonb NOT NULL CHECK (jsonb_typeof(intent) = 'object'),
          FOREIGN KEY(project_id,version_id) REFERENCES project_versions(project_id,id)
        );
        GRANT SELECT, INSERT ON analysis_preferences TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Preserve project analysis preferences")
