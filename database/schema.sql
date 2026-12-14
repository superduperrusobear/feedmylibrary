CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    telegram_id INTEGER NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    role TEXT NOT NULL CHECK (role IN ('admin', 'privileged', 'basic')),
    quota_bytes INTEGER,
    limit_count INTEGER,
    limit_seconds INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TEXT,
    halted_until TEXT,
    video_enabled INTEGER NOT NULL DEFAULT 0,
    video_max_bytes INTEGER,
    video_quota_bytes INTEGER,
    video_lease_seconds INTEGER,
    audio_max_bytes INTEGER,
    audio_quota_bytes INTEGER,
    purged_at TEXT,
    jellyfin_id TEXT,
    jellyfin_video_id TEXT
);

CREATE TABLE IF NOT EXISTS invites (
    id INTEGER PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('privileged', 'basic')),
    created_by INTEGER NOT NULL REFERENCES users (id),
    expires_at TEXT NOT NULL,
    used_by INTEGER REFERENCES users (id),
    used_at TEXT
);

CREATE TABLE IF NOT EXISTS libraries (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    owner_id INTEGER NOT NULL REFERENCES users (id),
    public INTEGER NOT NULL DEFAULT 0,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    deleted_at TEXT,
    jellyfin_id TEXT
);

CREATE TABLE IF NOT EXISTS library_members (
    library_id INTEGER NOT NULL REFERENCES libraries (id),
    user_id INTEGER NOT NULL REFERENCES users (id),
    role TEXT NOT NULL CHECK (role IN ('owner', 'contributor', 'subscriber')),
    PRIMARY KEY (library_id, user_id)
);

CREATE TABLE IF NOT EXISTS push_requests (
    id INTEGER PRIMARY KEY,
    library_id INTEGER NOT NULL REFERENCES libraries (id),
    user_id INTEGER NOT NULL REFERENCES users (id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'allowed', 'denied')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id),
    library_id INTEGER NOT NULL REFERENCES libraries (id),
    chat_id INTEGER NOT NULL,
    message_id INTEGER,
    track TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    paths TEXT NOT NULL DEFAULT '[]',
    size INTEGER NOT NULL DEFAULT 0,
    saved_at TEXT,
    error TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    user_id INTEGER REFERENCES users (id),
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id),
    title TEXT NOT NULL,
    source_url TEXT NOT NULL,
    path TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'stored',
    expires_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS jobs_user_status ON jobs (user_id, status);
CREATE INDEX IF NOT EXISTS jobs_library_status ON jobs (library_id, status);
CREATE INDEX IF NOT EXISTS jobs_message ON jobs (chat_id, message_id);
CREATE INDEX IF NOT EXISTS requests_pending ON push_requests (library_id, user_id, status);
CREATE INDEX IF NOT EXISTS audit_user ON audit_log (user_id, id);
CREATE INDEX IF NOT EXISTS videos_user_status ON videos (user_id, status);
CREATE INDEX IF NOT EXISTS videos_expiry ON videos (status, expires_at);
