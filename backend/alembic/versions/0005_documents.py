"""Private project originals and append-only processing history."""

from alembic import op

revision = "0005_documents"
down_revision = "0004_calculations"


def upgrade():
    op.execute("""
    CREATE TABLE documents(
      id uuid PRIMARY KEY,project_id uuid NOT NULL REFERENCES projects,
      original_name varchar(180) NOT NULL,kind text NOT NULL,mime text NOT NULL,
      size_bytes bigint NOT NULL CHECK(size_bytes>0),sha256 char(64) NOT NULL,
      scan text NOT NULL CHECK(scan IN ('NOT_SCANNED','CLEAN')),
      upload_key uuid NOT NULL,position integer NOT NULL CHECK(position>=0),
      created_at timestamptz NOT NULL DEFAULT now(),archived_at timestamptz,
      UNIQUE(project_id,upload_key,position));
    CREATE INDEX docs_project ON documents(project_id,created_at DESC);
    CREATE TABLE document_runs(
      id uuid PRIMARY KEY,document_id uuid NOT NULL REFERENCES documents,
      version integer NOT NULL CHECK(version>0), request_key uuid NOT NULL,
      parser text NOT NULL,limits jsonb NOT NULL,
      state text NOT NULL DEFAULT 'UPLOADED' CHECK(state IN
        ('UPLOADED','WAITING','RUNNING','PROCESSED','PARTIAL','FAILED','REJECTED')),
      attempt integer NOT NULL DEFAULT 0 CHECK(attempt BETWEEN 0 AND 3),
      due timestamptz NOT NULL DEFAULT now(),error text,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(document_id,version), UNIQUE(document_id,request_key));
    CREATE UNIQUE INDEX document_active ON document_runs(document_id)
      WHERE state IN ('UPLOADED','WAITING','RUNNING');
    CREATE INDEX document_due ON document_runs(due) WHERE state IN ('UPLOADED','WAITING','RUNNING');
    CREATE TABLE normalized_documents(
      run_id uuid PRIMARY KEY REFERENCES document_runs, schema_version text NOT NULL,
      metadata jsonb NOT NULL,warnings jsonb NOT NULL,complete boolean NOT NULL);
    CREATE TABLE document_blocks(
      run_id uuid REFERENCES normalized_documents, position integer NOT NULL,
      kind text NOT NULL,locator jsonb NOT NULL,content json NOT NULL,
      PRIMARY KEY(run_id,position));
    CREATE TABLE document_fragments(
      run_id uuid REFERENCES normalized_documents,position integer NOT NULL,
      block_position integer NOT NULL,heading text,body text NOT NULL,sha256 char(64) NOT NULL,
      PRIMARY KEY(run_id,position), FOREIGN KEY(run_id,block_position) REFERENCES document_blocks);
    CREATE FUNCTION document_terminal_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF OLD.state NOT IN ('UPLOADED','WAITING','RUNNING') THEN RAISE EXCEPTION 'terminal document'; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER protect_document_run BEFORE UPDATE ON document_runs
      FOR EACH ROW EXECUTE FUNCTION document_terminal_guard();
    GRANT SELECT, INSERT ON documents,document_runs,normalized_documents,document_blocks,document_fragments TO kontur_app;
    GRANT UPDATE(archived_at) ON documents TO kontur_app;
    GRANT UPDATE(state,attempt,due,error) ON document_runs TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup. No automatic document deletion.")
