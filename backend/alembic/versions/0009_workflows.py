"""Versioned workflow definitions, step leases and immutable audit events."""

from alembic import op

revision = "0009_workflows"
down_revision = "0008_web_research"


def upgrade():
    op.execute("""
    CREATE TABLE workflow_definitions(
      project_id uuid REFERENCES projects, name varchar(80), version integer CHECK(version>0),
      graph jsonb NOT NULL, PRIMARY KEY(project_id,name,version)
    );
    CREATE TABLE workflows(
      id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES projects,
      owner_id uuid NOT NULL REFERENCES users, input_version uuid NOT NULL, scenario_id uuid,
      name varchar(80) NOT NULL, version integer NOT NULL, request_key uuid NOT NULL,
      state text NOT NULL CHECK(state IN ('CREATED','QUEUED','RUNNING','WAITING_FOR_INPUT',
        'WAITING_FOR_APPROVAL','SUCCEEDED','PARTIAL','FAILED','CANCELLED','BLOCKED')),
      created_at timestamptz NOT NULL DEFAULT now(), deadline timestamptz,
      FOREIGN KEY(project_id,input_version) REFERENCES project_versions(project_id,id),
      FOREIGN KEY(input_version,scenario_id) REFERENCES version_scenarios(version_id,scenario_id),
      FOREIGN KEY(project_id,name,version) REFERENCES workflow_definitions,
      UNIQUE(project_id,request_key)
    );
    CREATE TABLE workflow_steps(
      workflow_id uuid REFERENCES workflows, name varchar(40), token uuid UNIQUE NOT NULL,
      state text NOT NULL DEFAULT 'CREATED' CHECK(state IN ('CREATED','QUEUED','RUNNING',
        'WAITING_FOR_INPUT','WAITING_FOR_APPROVAL','SUCCEEDED','FAILED','CANCELLED','BLOCKED','SKIPPED')),
      attempt integer NOT NULL DEFAULT 0 CHECK(attempt BETWEEN 0 AND 3),
      due timestamptz NOT NULL DEFAULT now(), result jsonb, error text,
      PRIMARY KEY(workflow_id,name)
    );
    CREATE INDEX workflow_steps_due ON workflow_steps(due) WHERE state IN ('QUEUED','RUNNING','WAITING_FOR_INPUT');
    CREATE INDEX workflow_project ON workflows(project_id,created_at DESC);
    CREATE TABLE workflow_events(
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      workflow_id uuid NOT NULL REFERENCES workflows, step varchar(40),
      event text NOT NULL, actor uuid REFERENCES users, data jsonb NOT NULL DEFAULT '{}',
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX workflow_events_run ON workflow_events(workflow_id,id);
    GRANT SELECT, INSERT ON workflow_definitions,workflows,workflow_steps,workflow_events TO kontur_app;
    GRANT UPDATE(state,deadline) ON workflows TO kontur_app;
    GRANT UPDATE(state,attempt,due,result,error) ON workflow_steps TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Preserve workflow history")
