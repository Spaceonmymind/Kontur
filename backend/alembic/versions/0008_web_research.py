"""Project research jobs and append-only source snapshots."""

from alembic import op

revision = "0008_web_research"
down_revision = "0007_ai_config"


def upgrade():
    op.execute("""
    CREATE TABLE web_research_jobs (
      id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES projects,
      request_key uuid NOT NULL, parent uuid,
      spec jsonb NOT NULL, config_version text NOT NULL DEFAULT '1',
      state text NOT NULL DEFAULT 'WAITING' CHECK(state IN ('WAITING','RUNNING','COMPLETE','PARTIAL','FAILED')),
      attempt integer NOT NULL DEFAULT 0 CHECK(attempt BETWEEN 0 AND 3),
      due timestamptz NOT NULL DEFAULT now(), created_at timestamptz NOT NULL DEFAULT now(),
      finished_at timestamptz, error text,
      UNIQUE(project_id,request_key), UNIQUE(project_id,id),
      FOREIGN KEY(project_id,parent) REFERENCES web_research_jobs(project_id,id)
    );
    CREATE INDEX web_research_due ON web_research_jobs(due) WHERE state IN ('WAITING','RUNNING');
    CREATE INDEX web_research_project ON web_research_jobs(project_id,created_at DESC);
    CREATE TABLE web_research_sources(
      id uuid PRIMARY KEY, job_id uuid NOT NULL REFERENCES web_research_jobs,
      url text NOT NULL, digest char(64), fetched_at timestamptz NOT NULL DEFAULT now(),
      data jsonb NOT NULL, UNIQUE(job_id,url)
    );
    CREATE INDEX web_research_source_job ON web_research_sources(job_id);
    GRANT SELECT, INSERT ON web_research_jobs,web_research_sources TO kontur_app;
    GRANT UPDATE(state,attempt,due,finished_at,error) ON web_research_jobs TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Preserve research history")
