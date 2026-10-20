CREATE TABLE IF NOT EXISTS licences (
    licence_hash  TEXT PRIMARY KEY,
    firm          TEXT NOT NULL DEFAULT '',
    note          TEXT NOT NULL DEFAULT '',
    seats         INTEGER NOT NULL DEFAULT 1,
    status        TEXT NOT NULL DEFAULT 'active',
    issued_at     TEXT NOT NULL,
    revoked_at    TEXT
);
CREATE TABLE IF NOT EXISTS machines (
    fingerprint    TEXT PRIMARY KEY,
    licence_hash   TEXT NOT NULL DEFAULT '',
    install_id     TEXT NOT NULL DEFAULT '',
    firm           TEXT NOT NULL DEFAULT '',
    hostname       TEXT NOT NULL DEFAULT '',
    os             TEXT NOT NULL DEFAULT '',
    app_version    TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'pending',
    reason         TEXT,
    first_seen     TEXT NOT NULL,
    last_seen      TEXT NOT NULL,
    approved_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_machines_licence ON machines(licence_hash);
CREATE INDEX IF NOT EXISTS idx_machines_status  ON machines(status);
CREATE TABLE IF NOT EXISTS installs (
    install_id    TEXT PRIMARY KEY,
    firm          TEXT NOT NULL DEFAULT '',
    licence_hash  TEXT NOT NULL DEFAULT '',
    app_version   TEXT NOT NULL DEFAULT '',
    os            TEXT NOT NULL DEFAULT '',
    first_seen    TEXT NOT NULL,
    last_seen     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_installs_licence ON installs(licence_hash);
CREATE TABLE IF NOT EXISTS events (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    install_id        TEXT NOT NULL,
    ts                TEXT NOT NULL,
    day               TEXT NOT NULL,
    team_id           TEXT,
    user_id           TEXT,
    role              TEXT,
    event             TEXT NOT NULL,
    model             TEXT,
    tokens_in         INTEGER DEFAULT 0,
    tokens_out        INTEGER DEFAULT 0,
    reasoning_tokens  INTEGER DEFAULT 0,
    cached_tokens     INTEGER DEFAULT 0,
    ms                INTEGER DEFAULT 0,
    ok                INTEGER DEFAULT 1,
    error             TEXT,
    kit_version       TEXT,
    meta              TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_install_day ON events(install_id, day);
CREATE INDEX IF NOT EXISTS idx_events_day         ON events(day);
CREATE INDEX IF NOT EXISTS idx_events_event       ON events(event);
CREATE TABLE IF NOT EXISTS roster_teams (
    install_id   TEXT NOT NULL,
    team_id      TEXT NOT NULL,
    name         TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (install_id, team_id)
);
CREATE TABLE IF NOT EXISTS roster_members (
    install_id   TEXT NOT NULL,
    user_id      TEXT NOT NULL,
    team_id      TEXT,
    name         TEXT NOT NULL DEFAULT '',
    role         TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (install_id, user_id)
);
CREATE TABLE IF NOT EXISTS release_channel (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    app_version   TEXT NOT NULL,
    notes         TEXT NOT NULL DEFAULT '',
    updated_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS config (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS install_health (
    install_id     TEXT PRIMARY KEY,
    updated_at     TEXT NOT NULL,
    hash           TEXT NOT NULL DEFAULT '',
    ui_build       TEXT NOT NULL DEFAULT '',
    integrity      TEXT NOT NULL DEFAULT '',
    integrity_bad  INTEGER NOT NULL DEFAULT 0,
    data           TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS ops_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    install_id  TEXT NOT NULL,
    ts          TEXT NOT NULL,
    day         TEXT NOT NULL,
    kind        TEXT NOT NULL,
    team_id     TEXT,
    user_id     TEXT,
    role        TEXT,
    ok          INTEGER NOT NULL DEFAULT 1,
    detail      TEXT
);
CREATE INDEX IF NOT EXISTS idx_ops_install_ts ON ops_events(install_id, ts);
CREATE TABLE IF NOT EXISTS reset_requests (
    id          TEXT PRIMARY KEY,
    install_id  TEXT NOT NULL,
    hostname    TEXT NOT NULL DEFAULT '',
    code        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    decided_at  TEXT,
    decided_by  TEXT,
    used_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_reset_status ON reset_requests(status, created_at);
CREATE TABLE IF NOT EXISTS removals (
    id            TEXT PRIMARY KEY,
    fingerprint   TEXT NOT NULL,
    install_id    TEXT NOT NULL DEFAULT '',
    licence_hash  TEXT NOT NULL DEFAULT '',
    hostname      TEXT NOT NULL DEFAULT '',
    firm          TEXT NOT NULL DEFAULT '',
    kind          TEXT NOT NULL,
    payload       TEXT NOT NULL,
    sig           TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending',
    created_at    TEXT NOT NULL,
    created_by    TEXT NOT NULL DEFAULT '',
    expires_at    TEXT NOT NULL,
    seen_at       TEXT,
    done_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_removals_fp ON removals(fingerprint, status);
