"""Owner-scoped immutable export snapshots and durable jobs."""

from alembic import op

revision = "0015_exports"
down_revision = "0014_investment_history"


def upgrade():
    op.execute("""
    CREATE TABLE export_jobs (
      id uuid PRIMARY KEY,
      project_id uuid NOT NULL REFERENCES projects,
      version_id uuid NOT NULL,
      owner_id uuid NOT NULL REFERENCES users,
      format text NOT NULL CHECK(format IN ('xlsx','docx','pptx')),
      template text NOT NULL,
      snapshot json NOT NULL CHECK(json_typeof(snapshot)='object'),
      digest char(64) NOT NULL,
      state text NOT NULL DEFAULT 'WAITING' CHECK(state IN ('WAITING','RUNNING','READY','FAILED')),
      due timestamptz NOT NULL DEFAULT clock_timestamp(),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      finished_at timestamptz,
      sha256 char(64),
      size_bytes integer CHECK(size_bytes BETWEEN 1 AND 8388608),
      error text,
      CHECK ((state='READY')=(sha256 IS NOT NULL AND size_bytes IS NOT NULL)),
      FOREIGN KEY(project_id,version_id) REFERENCES project_versions(project_id,id),
      UNIQUE(project_id,digest),
      UNIQUE(project_id,id)
    );
    CREATE INDEX export_history ON export_jobs(project_id,created_at DESC,id);
    CREATE INDEX export_owner ON export_jobs(owner_id,created_at DESC);
    CREATE INDEX export_due ON export_jobs(due) WHERE state IN ('WAITING','RUNNING');
    CREATE FUNCTION guard_export_state() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NOT ((OLD.state='WAITING' AND NEW.state IN ('WAITING','RUNNING'))
           OR (OLD.state='RUNNING' AND NEW.state IN ('READY','FAILED'))) THEN
        RAISE EXCEPTION 'invalid export transition';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER immutable_export BEFORE UPDATE ON export_jobs
      FOR EACH ROW EXECUTE FUNCTION guard_export_state();
    GRANT SELECT, INSERT ON export_jobs TO kontur_app;
    GRANT UPDATE(state,due,finished_at,sha256,size_bytes,error) ON export_jobs TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Preserve export snapshots")
