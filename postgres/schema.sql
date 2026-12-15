CREATE TABLE IF NOT EXISTS workspaces (
    id BIGSERIAL PRIMARY KEY,
    workspace_key TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    data_mode TEXT NOT NULL DEFAULT 'postgres' CHECK (data_mode IN ('postgres', 'live')),
    expected_period DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE workspaces DROP CONSTRAINT IF EXISTS workspaces_data_mode_check;
ALTER TABLE workspaces ALTER COLUMN data_mode SET DEFAULT 'postgres';
ALTER TABLE workspaces ADD CONSTRAINT workspaces_data_mode_check CHECK (data_mode IN ('postgres', 'live', 'demo'));

CREATE TABLE IF NOT EXISTS monitored_tables (
    id BIGSERIAL PRIMARY KEY,
    workspace_id BIGINT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    table_name TEXT NOT NULL,
    domain TEXT NOT NULL DEFAULT 'Operasional',
    source_system TEXT NOT NULL DEFAULT 'CTL',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (workspace_id, table_name)
);

CREATE TABLE IF NOT EXISTS monitoring_snapshots (
    id BIGSERIAL PRIMARY KEY,
    table_id BIGINT NOT NULL REFERENCES monitored_tables(id) ON DELETE CASCADE,
    data_period DATE NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    is_demo BOOLEAN NOT NULL DEFAULT FALSE,

    server_expected_files INTEGER NOT NULL DEFAULT 0 CHECK (server_expected_files >= 0),
    server_found_files INTEGER NOT NULL DEFAULT 0 CHECK (server_found_files >= 0),
    server_expected_size_mb BIGINT NOT NULL DEFAULT 0 CHECK (server_expected_size_mb >= 0),
    server_actual_size_mb BIGINT NOT NULL DEFAULT 0 CHECK (server_actual_size_mb >= 0),
    server_arrival_time TIME,
    server_expected_arrival TIME,
    server_duplicate_files INTEGER NOT NULL DEFAULT 0 CHECK (server_duplicate_files >= 0),
    server_checksum_match BOOLEAN NOT NULL DEFAULT TRUE,
    server_period DATE,

    ctl_files INTEGER CHECK (ctl_files IS NULL OR ctl_files >= 0),
    ctl_records BIGINT CHECK (ctl_records IS NULL OR ctl_records >= 0),
    ctl_checksum TEXT,
    ctl_parsed BOOLEAN NOT NULL DEFAULT FALSE,

    anr_files INTEGER CHECK (anr_files IS NULL OR anr_files >= 0),
    anr_records BIGINT CHECK (anr_records IS NULL OR anr_records >= 0),
    anr_checksum TEXT,
    anr_period DATE,
    anr_parsed BOOLEAN NOT NULL DEFAULT FALSE,

    base_files INTEGER CHECK (base_files IS NULL OR base_files >= 0),
    base_records BIGINT CHECK (base_records IS NULL OR base_records >= 0),
    base_period DATE,
    base_duplicate_records BIGINT NOT NULL DEFAULT 0 CHECK (base_duplicate_records >= 0),

    checked_at TIME,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE monitoring_snapshots ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_monitoring_snapshots_latest
    ON monitoring_snapshots (table_id, data_period DESC, captured_at DESC);

CREATE TABLE IF NOT EXISTS ingestion_batches (
    id BIGSERIAL PRIMARY KEY,
    workspace_id BIGINT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    batch_id TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    data_period DATE NOT NULL,
    table_count INTEGER NOT NULL CHECK (table_count > 0),
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (workspace_id, batch_id)
);

CREATE TABLE IF NOT EXISTS incidents (
    incident_key TEXT PRIMARY KEY,
    workspace_id BIGINT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    table_id BIGINT NOT NULL REFERENCES monitored_tables(id) ON DELETE CASCADE,
    issue TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL CHECK (severity IN ('Kritis', 'Peringatan', 'Informasi')),
    detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    owner TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Baru',
    event_count INTEGER NOT NULL DEFAULT 1 CHECK (event_count > 0),
    is_demo BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE incidents ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_incidents_workspace_status
    ON incidents (workspace_id, status, detected_at DESC);

CREATE TABLE IF NOT EXISTS check_runs (
    id BIGSERIAL PRIMARY KEY,
    workspace_id BIGINT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    trigger_source TEXT NOT NULL DEFAULT 'admin',
    is_demo BOOLEAN NOT NULL DEFAULT FALSE,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

ALTER TABLE check_runs ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS check_run_results (
    id BIGSERIAL PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES check_runs(id) ON DELETE CASCADE,
    table_id BIGINT NOT NULL REFERENCES monitored_tables(id) ON DELETE CASCADE,
    server_status TEXT NOT NULL,
    delta_ctl_anr_files INTEGER,
    delta_ctl_anr_records BIGINT,
    delta_anr_base_files INTEGER,
    delta_anr_base_records BIGINT,
    result TEXT NOT NULL,
    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, table_id)
);

CREATE INDEX IF NOT EXISTS idx_check_results_latest
    ON check_run_results (table_id, checked_at DESC);

CREATE TABLE IF NOT EXISTS admin_settings (
    workspace_id BIGINT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    setting_key TEXT NOT NULL,
    setting_value JSONB NOT NULL DEFAULT '{}'::JSONB,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (workspace_id, setting_key)
);

CREATE TABLE IF NOT EXISTS notification_state (
    workspace_id BIGINT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    notification_key TEXT NOT NULL,
    state_fingerprint TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (workspace_id, notification_key)
);

CREATE TABLE IF NOT EXISTS audit_events (
    id BIGSERIAL PRIMARY KEY,
    workspace_id BIGINT REFERENCES workspaces(id) ON DELETE SET NULL,
    actor TEXT NOT NULL DEFAULT 'Admin lokal',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_key TEXT,
    details JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS app_users (
    id BIGSERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'monitoring')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS app_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    revoked_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_app_sessions_user_expiry
    ON app_sessions (user_id, expires_at DESC);

CREATE TABLE IF NOT EXISTS user_activity (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT REFERENCES app_users(id) ON DELETE SET NULL,
    username TEXT NOT NULL,
    action TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::JSONB,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_user_activity_user_time
    ON user_activity (user_id, occurred_at DESC);

CREATE INDEX IF NOT EXISTS idx_user_activity_time
    ON user_activity (occurred_at DESC);
