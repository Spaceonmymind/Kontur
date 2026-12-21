"""Protect completed workflow records from subsequent application updates."""
from alembic import op

revision = "0010_workflow_immutability"
down_revision = "0009_workflows"


def upgrade():
    op.execute("""
    CREATE FUNCTION protect_workflow_terminal() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_TABLE_NAME='workflows' AND OLD.state IN
        ('SUCCEEDED','PARTIAL','FAILED','CANCELLED','BLOCKED') THEN
        RAISE EXCEPTION 'terminal workflow';
      END IF;
      IF TG_TABLE_NAME='workflow_steps' AND OLD.state IN
        ('SUCCEEDED','FAILED','CANCELLED','BLOCKED','SKIPPED') THEN
        RAISE EXCEPTION 'terminal workflow step';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER protect_workflow_terminal BEFORE UPDATE ON workflows
      FOR EACH ROW EXECUTE FUNCTION protect_workflow_terminal();
    CREATE TRIGGER protect_workflow_step_terminal BEFORE UPDATE ON workflow_steps
      FOR EACH ROW EXECUTE FUNCTION protect_workflow_terminal();
    """)


def downgrade():
    raise RuntimeError("Preserve workflow immutability")
