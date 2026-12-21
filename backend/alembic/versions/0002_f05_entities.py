"""F-05 domain foundation; no financial calculation data.

Revision ID: 0002_f05_entities
"""
from alembic import op

revision = "0002_f05_entities"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE users (
      id uuid PRIMARY KEY,
      email varchar(254) NOT NULL UNIQUE CHECK (email = lower(email)),
      password_hash text NOT NULL,
      role varchar(10) NOT NULL CHECK (role IN ('USER','ADMIN')),
      is_active boolean NOT NULL DEFAULT true,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE user_sessions (
      id uuid PRIMARY KEY,
      user_id uuid NOT NULL REFERENCES users(id),
      token_hash varchar(64) NOT NULL UNIQUE,
      csrf_hash varchar(64) NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      expires_at timestamptz NOT NULL,
      revoked_at timestamptz,
      CHECK (expires_at > created_at)
    );
    CREATE INDEX user_sessions_user_idx ON user_sessions(user_id);
    CREATE TABLE projects (
      id uuid PRIMARY KEY,
      owner_id uuid NOT NULL REFERENCES users(id),
      name varchar(200) NOT NULL CHECK (length(trim(name)) > 0),
      description varchar(2000) NOT NULL DEFAULT '',
      revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
      archived_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX projects_owner_created_idx ON projects(owner_id, created_at DESC, id);
    CREATE TABLE project_versions (
      id uuid PRIMARY KEY,
      project_id uuid NOT NULL REFERENCES projects(id),
      version_number integer NOT NULL CHECK (version_number > 0),
      name varchar(200) NOT NULL,
      description varchar(2000) NOT NULL,
      project_revision integer NOT NULL CHECK (project_revision > 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (project_id, version_number)
    );
    CREATE TABLE version_scenarios (
      version_id uuid NOT NULL REFERENCES project_versions(id),
      scenario_id uuid NOT NULL,
      name varchar(200) NOT NULL,
      description varchar(2000) NOT NULL,
      scenario_revision integer NOT NULL CHECK (scenario_revision > 0),
      PRIMARY KEY (version_id, scenario_id)
    );
    CREATE TABLE project_scenarios (
      id uuid PRIMARY KEY,
      project_id uuid NOT NULL REFERENCES projects(id),
      name varchar(200) NOT NULL CHECK (length(trim(name)) > 0),
      description varchar(2000) NOT NULL DEFAULT '',
      revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (project_id, name)
    );
    CREATE INDEX project_scenarios_project_idx ON project_scenarios(project_id);
    CREATE FUNCTION lock_scenario_project() RETURNS trigger LANGUAGE plpgsql
    SET search_path = pg_catalog, public AS $$
    BEGIN
      IF TG_OP = 'UPDATE' AND NEW.project_id <> OLD.project_id THEN
        RAISE EXCEPTION 'scenario project cannot change';
      END IF;
      PERFORM 1 FROM public.projects WHERE id = COALESCE(NEW.project_id, OLD.project_id) FOR UPDATE;
      RETURN COALESCE(NEW, OLD);
    END $$;
    CREATE TRIGGER scenario_project_lock BEFORE INSERT OR UPDATE OR DELETE ON project_scenarios
      FOR EACH ROW EXECUTE FUNCTION lock_scenario_project();
    CREATE TABLE audit_events (
      id uuid PRIMARY KEY,
      actor_id uuid REFERENCES users(id),
      event_type varchar(80) NOT NULL,
      object_type varchar(40),
      object_id uuid,
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX audit_events_object_idx ON audit_events(object_type, object_id, created_at DESC);
    CREATE INDEX audit_events_actor_idx ON audit_events(actor_id, created_at DESC);
    GRANT SELECT, INSERT ON users, user_sessions, projects, project_scenarios TO kontur_app;
    GRANT UPDATE (password_hash, is_active, updated_at) ON users TO kontur_app;
    GRANT UPDATE (revoked_at) ON user_sessions TO kontur_app;
    GRANT UPDATE (name, description, revision, archived_at, updated_at) ON projects TO kontur_app;
    GRANT UPDATE (name, description, revision, updated_at) ON project_scenarios TO kontur_app;
    GRANT SELECT ON project_versions, version_scenarios TO kontur_app;
    GRANT SELECT, INSERT ON audit_events TO kontur_app;
    CREATE FUNCTION create_project_version(p_project_id uuid, p_owner_id uuid, p_version_id uuid)
    RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    DECLARE p public.projects%ROWTYPE; next_number integer;
    BEGIN
      SELECT * INTO p FROM public.projects
        WHERE id = p_project_id AND owner_id = p_owner_id FOR UPDATE;
      IF NOT FOUND THEN RETURN NULL; END IF;
      SELECT COALESCE(MAX(version_number), 0) + 1 INTO next_number
        FROM public.project_versions WHERE project_id = p_project_id;
      INSERT INTO public.project_versions(id, project_id, version_number, name, description, project_revision)
        VALUES (p_version_id, p.id, next_number, p.name, p.description, p.revision);
      INSERT INTO public.version_scenarios(version_id, scenario_id, name, description, scenario_revision)
        SELECT p_version_id, id, name, description, revision FROM public.project_scenarios
        WHERE project_id = p_project_id;
      RETURN p_version_id;
    END $$;
    REVOKE ALL ON FUNCTION create_project_version(uuid, uuid, uuid) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION create_project_version(uuid, uuid, uuid) TO kontur_app;
    """)


def downgrade():
    raise RuntimeError("Destructive downgrade is intentionally disabled; restore a verified backup")
