"""Append-only research snapshots and single-assignment output documents."""

from alembic import op

revision = "0004_calculations"
down_revision = "0003_version_idempotency"


def upgrade():
    op.execute("""
    ALTER TABLE project_versions ADD UNIQUE(project_id,id);
    ALTER TABLE project_scenarios ADD UNIQUE(project_id,id);
    CREATE TABLE calculation_jobs(
      id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES projects,
      version_id uuid NOT NULL, scenario_id uuid, request_key uuid NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      state text NOT NULL DEFAULT 'WAITING' CHECK(state IN ('WAITING','RUNNING','SUCCEEDED','PARTIAL','FAILED')),
      attempt integer NOT NULL DEFAULT 0 CHECK(attempt BETWEEN 0 AND 3),
      due timestamptz NOT NULL DEFAULT now(), failure text,
      UNIQUE(project_id,request_key),
      FOREIGN KEY(project_id,version_id) REFERENCES project_versions(project_id,id),
      FOREIGN KEY(project_id,scenario_id) REFERENCES project_scenarios(project_id,id),
      FOREIGN KEY(version_id,scenario_id) REFERENCES version_scenarios(version_id,scenario_id)
    );
    CREATE INDEX calculation_due ON calculation_jobs(due) WHERE state IN ('WAITING','RUNNING');
    CREATE INDEX calculation_history ON calculation_jobs(project_id,created_at DESC,id);
    CREATE TABLE calculation_inputs(
      job_id uuid PRIMARY KEY REFERENCES calculation_jobs,
      digest char(64) NOT NULL, snapshot json NOT NULL CHECK(json_typeof(snapshot)='object')
    );
    CREATE TABLE calculation_results(
      job_id uuid PRIMARY KEY REFERENCES calculation_inputs,
      metrics json NOT NULL CHECK(json_typeof(metrics)='object'),
      series json NOT NULL CHECK(json_typeof(series)='array'),
      errors json NOT NULL CHECK(json_typeof(errors)='array'),
      trace json NOT NULL CHECK(json_typeof(trace)='array'),
      completed_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE FUNCTION guard_calculation() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF OLD.state NOT IN ('WAITING','RUNNING') THEN RAISE EXCEPTION 'terminal job'; END IF;
      IF (NEW.state IN ('SUCCEEDED','PARTIAL')) IS DISTINCT FROM
         EXISTS(SELECT 1 FROM calculation_results WHERE job_id=OLD.id)
         THEN RAISE EXCEPTION 'inconsistent result'; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER immutable_job BEFORE UPDATE ON calculation_jobs
      FOR EACH ROW EXECUTE FUNCTION guard_calculation();
    GRANT SELECT, INSERT ON calculation_inputs, calculation_results TO kontur_app;
    GRANT SELECT, INSERT(id,project_id,version_id,scenario_id,request_key),
      UPDATE(state,attempt,due,failure) ON calculation_jobs TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of deleting calculations")
