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
