BEGIN;

DO $$ BEGIN
    CREATE TYPE user_role AS ENUM ('engineer', 'director', 'admin');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE offer_status AS ENUM (
        'draft', 'submitted', 'changes_requested', 'rejected', 'approved'
    );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE review_decision AS ENUM ('approve', 'reject', 'request_changes');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE incident_status AS ENUM ('open', 'investigating', 'resolved');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE revision_origin AS ENUM ('generated', 'engineer_edit', 'requested_change');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE generation_status AS ENUM ('running', 'succeeded', 'failed');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email text NOT NULL,
    full_name text NOT NULL,
    password_hash text NOT NULL,
    role user_role NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_uidx ON users (lower(email));

CREATE TABLE IF NOT EXISTS demands (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    engineer_id bigint NOT NULL REFERENCES users(id),
    source_text text NOT NULL,
    source_file_name text,
    source_file_path text,
    extracted_data jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (length(btrim(source_text)) > 0)
);

CREATE TABLE IF NOT EXISTS offers (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    demand_id bigint NOT NULL UNIQUE REFERENCES demands(id) ON DELETE CASCADE,
    engineer_id bigint NOT NULL REFERENCES users(id),
    status offer_status NOT NULL DEFAULT 'draft',
    offer_type text NOT NULL DEFAULT 'commercial' CHECK (offer_type IN ('commercial', 'technical')),
    title text NOT NULL,
    current_content text NOT NULL,
    current_structure jsonb NOT NULL DEFAULT '{}'::jsonb,
    current_quality jsonb NOT NULL DEFAULT '{}'::jsonb,
    confidence text,
    submitted_at timestamptz,
    decided_at timestamptz,
    archived_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS offers_status_idx ON offers (status);
CREATE INDEX IF NOT EXISTS offers_engineer_idx ON offers (engineer_id);

CREATE TABLE IF NOT EXISTS offer_revisions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    offer_id bigint NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
    revision_number integer NOT NULL,
    author_id bigint REFERENCES users(id),
    origin revision_origin NOT NULL,
    content text NOT NULL,
    structure jsonb NOT NULL DEFAULT '{}'::jsonb,
    quality jsonb NOT NULL DEFAULT '{}'::jsonb,
    modification_percent numeric(5,2),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (offer_id, revision_number),
    CHECK (modification_percent IS NULL OR modification_percent BETWEEN 0 AND 100)
);

CREATE TABLE IF NOT EXISTS reviews (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    offer_id bigint NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
    director_id bigint NOT NULL REFERENCES users(id),
    decision review_decision NOT NULL,
    comment text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (
        decision = 'approve'
        OR (comment IS NOT NULL AND length(btrim(comment)) > 0)
    )
);
CREATE INDEX IF NOT EXISTS reviews_offer_idx ON reviews (offer_id, created_at);

CREATE TABLE IF NOT EXISTS generation_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    demand_id bigint NOT NULL REFERENCES demands(id) ON DELETE CASCADE,
    offer_id bigint REFERENCES offers(id) ON DELETE SET NULL,
    status generation_status NOT NULL,
    text_model text,
    vision_model text,
    embedding_model text,
    prompt_version text,
    duration_ms integer,
    extraction_quality jsonb NOT NULL DEFAULT '{}'::jsonb,
    result_summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    CHECK (duration_ms IS NULL OR duration_ms >= 0)
);

CREATE TABLE IF NOT EXISTS incidents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    offer_id bigint REFERENCES offers(id) ON DELETE SET NULL,
    generation_run_id bigint REFERENCES generation_runs(id) ON DELETE SET NULL,
    reported_by_id bigint NOT NULL REFERENCES users(id),
    assigned_admin_id bigint REFERENCES users(id),
    description text NOT NULL,
    status incident_status NOT NULL DEFAULT 'open',
    admin_notes text,
    resolved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (length(btrim(description)) > 0)
);
CREATE INDEX IF NOT EXISTS incidents_status_idx ON incidents (status);

CREATE TABLE IF NOT EXISTS attachments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    demand_id bigint REFERENCES demands(id) ON DELETE CASCADE,
    offer_id bigint REFERENCES offers(id) ON DELETE CASCADE,
    original_name text NOT NULL,
    storage_path text NOT NULL,
    content_type text NOT NULL,
    size_bytes bigint NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((demand_id IS NOT NULL) <> (offer_id IS NOT NULL)),
    CHECK (size_bytes >= 0)
);

CREATE TABLE IF NOT EXISTS audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id bigint REFERENCES users(id),
    offer_id bigint REFERENCES offers(id) ON DELETE SET NULL,
    event_type text NOT NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_events_offer_idx ON audit_events (offer_id, created_at);

-- Historical extracted documents remain knowledge-base records, not workflow offers.
CREATE TABLE IF NOT EXISTS knowledge_documents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    legacy_document_id text NOT NULL UNIQUE,
    document_type text NOT NULL,
    source_file_name text NOT NULL,
    client text,
    category text,
    payload jsonb NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now(),
    CHECK (document_type IN ('demande', 'offre'))
);
CREATE INDEX IF NOT EXISTS knowledge_documents_type_idx
    ON knowledge_documents (document_type);

CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS users_set_updated_at ON users;
CREATE TRIGGER users_set_updated_at BEFORE UPDATE ON users
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

DROP TRIGGER IF EXISTS demands_set_updated_at ON demands;
CREATE TRIGGER demands_set_updated_at BEFORE UPDATE ON demands
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

DROP TRIGGER IF EXISTS offers_set_updated_at ON offers;
CREATE TRIGGER offers_set_updated_at BEFORE UPDATE ON offers
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

DROP TRIGGER IF EXISTS incidents_set_updated_at ON incidents;
CREATE TRIGGER incidents_set_updated_at BEFORE UPDATE ON incidents
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

COMMIT;
