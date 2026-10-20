-- ParaIQ control plane — COMPLETE schema. Run this once on a new D1 database.
--
-- This file exists because the schema used to live in two files (schema.sql and
-- schema-v2.sql) and neither was complete on its own. Setting up a fresh
-- control plane from schema-v2-console.sql alone produced a Worker that served
-- licences correctly and then failed the moment an install reported usage,
-- because installs/events/release_channel were never created.
--
-- Every table the Worker queries is here (the seven licensing and usage tables,
-- config, and the fleet tables added in 0.7.14). Nothing else is.
--
-- WHAT LIVES HERE, AND WHAT DELIBERATELY DOES NOT
-- Here: which installations exist, which licence each holds, what version they
-- run, and how many tokens each team consumed.
-- Not here, ever: client names, case names, file names, message text, prompts
-- or completions. Those stay on the firm's machine. This side answers "who is
-- using what and what did it cost", and that needs counts, not content.

-- ---------------------------------------------------------------- licensing --

CREATE TABLE IF NOT EXISTS licences (
    licence_hash  TEXT PRIMARY KEY,
    firm          TEXT NOT NULL DEFAULT '',
    note          TEXT NOT NULL DEFAULT '',
    seats         INTEGER NOT NULL DEFAULT 1,
    status        TEXT NOT NULL DEFAULT 'active',
    issued_at     TEXT NOT NULL,
    revoked_at    TEXT
);

-- One row per physical machine. A new machine always arrives 'pending' and
-- waits to be approved by hand, even when the licence has a free seat.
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

-- ------------------------------------------------------------ installations --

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

-- ------------------------------------------------------------------- usage --

CREATE TABLE IF NOT EXISTS events (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    install_id        TEXT NOT NULL,
    ts                TEXT NOT NULL,
    day               TEXT NOT NULL,   -- YYYY-MM-DD, so rollups need no date maths
    -- Opaque ids. Enough to count per team and per person; not enough to name
    -- anybody, which is the point.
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
    error             TEXT,            -- a short reason only, never a payload
    kit_version       TEXT,
    meta              TEXT             -- compact JSON: provider, generation id, finish reason, timings
);
CREATE INDEX IF NOT EXISTS idx_events_install_day ON events(install_id, day);
CREATE INDEX IF NOT EXISTS idx_events_day         ON events(day);
CREATE INDEX IF NOT EXISTS idx_events_event       ON events(event);

-- ------------------------------------------------------------------ roster --
-- Pushed up by each install so the admin screen can show team structure
-- without the firm having to tell anyone anything by hand.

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

-- ----------------------------------------------------------------- updates --
-- The version installs are told to upgrade to. One row, id = 1.

CREATE TABLE IF NOT EXISTS release_channel (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    app_version   TEXT NOT NULL,
    notes         TEXT NOT NULL DEFAULT '',
    updated_at    TEXT NOT NULL
);

-- Supplier-wide settings that are not a licence: the per-task rate card, and
-- which endpoints may serve which model. Missing here until now, while the
-- Worker already wrote 'rates' into it — so a database built from THIS file
-- rather than the console script had no table to write to and every rate save
-- failed against a fresh D1.
CREATE TABLE IF NOT EXISTS config (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

-- ------------------------------------------------------------ fleet (0.7.14) --
-- What an install says about itself, and what we need to look after it. Written
-- to the free-tier rules in worker.js (see the FLEET block): few rows, one index
-- at most, D1 only, retention enforced by the Worker once a day.

-- One row per install: the latest health snapshot (version, screen build, file
-- integrity, Office, kit/key/lease state, clock skew, security software). Only
-- rewritten when it changes or is six hours old.
CREATE TABLE IF NOT EXISTS install_health (
    install_id     TEXT PRIMARY KEY,
    updated_at     TEXT NOT NULL,
    hash           TEXT NOT NULL DEFAULT '',
    ui_build       TEXT NOT NULL DEFAULT '',
    integrity      TEXT NOT NULL DEFAULT '',
    integrity_bad  INTEGER NOT NULL DEFAULT 0,
    data           TEXT NOT NULL DEFAULT '{}'
);

-- Sign-ins, failed sign-ins, app starts, install checks and applied changes.
-- Opaque ids only; names are joined from roster_members at read time.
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

-- Errors, one row per (fingerprint, install) with a counter, so a fault that
-- fires a thousand times costs one row. Message is a short scrubbed reason,
-- never a payload, a path or a file name.
CREATE TABLE IF NOT EXISTS errors (
    fp           TEXT NOT NULL,
    install_id   TEXT NOT NULL,
    kind         TEXT NOT NULL DEFAULT 'other',
    where_at     TEXT NOT NULL DEFAULT '',
    cls          TEXT NOT NULL DEFAULT '',
    message      TEXT NOT NULL DEFAULT '',
    app_version  TEXT NOT NULL DEFAULT '',
    ui_build     TEXT NOT NULL DEFAULT '',
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL,
    count        INTEGER NOT NULL DEFAULT 1,
    status       TEXT NOT NULL DEFAULT 'open',
    PRIMARY KEY (fp, install_id)
);
CREATE INDEX IF NOT EXISTS idx_errors_last ON errors(last_seen);

-- The change log: every successful admin write, secrets blanked.
CREATE TABLE IF NOT EXISTS audit (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    actor   TEXT NOT NULL DEFAULT 'admin',
    action  TEXT NOT NULL,
    target  TEXT NOT NULL DEFAULT '',
    detail  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts);

-- Support bundles, only ever stored against a request we opened ourselves.
CREATE TABLE IF NOT EXISTS diag (
    install_id    TEXT PRIMARY KEY,
    requested_at  TEXT NOT NULL,
    token         TEXT,
    received_at   TEXT,
    bundle        TEXT
);

-- A firm owner's forgotten-password requests (0.7.15). The owner presses a button,
-- reads the four-digit code to the supplier by phone, the supplier approves it in
-- the admin panel, and the owner's screen lets them choose a new password. No
-- password is ever stored or sent here; a few rows per firm per year.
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

-- Signed updates, repairs and removals (0.7.15). The Worker only relays: the supplier
-- signs releases and orders on their own PC. The zip itself is in KV, not here.
CREATE TABLE IF NOT EXISTS releases (
    channel      TEXT NOT NULL,
    version      TEXT NOT NULL,
    build_seq    INTEGER NOT NULL DEFAULT 0,
    release_json TEXT NOT NULL,
    sig          TEXT NOT NULL,
    zip_size     INTEGER NOT NULL DEFAULT 0,
    zip_sha256   TEXT NOT NULL DEFAULT '',
    has_package  INTEGER NOT NULL DEFAULT 0,
    uploaded_at  TEXT NOT NULL,
    PRIMARY KEY (channel, version)
);
CREATE TABLE IF NOT EXISTS update_orders (
    nonce        TEXT PRIMARY KEY,
    install_id   TEXT NOT NULL,
    channel      TEXT NOT NULL,
    action       TEXT NOT NULL,
    version      TEXT NOT NULL DEFAULT '',
    order_b64    TEXT NOT NULL,
    sig          TEXT NOT NULL,
    issued_at    INTEGER NOT NULL DEFAULT 0,
    expires_at   INTEGER NOT NULL,
    note         TEXT NOT NULL DEFAULT '',
    created_at   INTEGER NOT NULL,
    created_by   TEXT NOT NULL DEFAULT 'admin',
    cancelled_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_orders_install ON update_orders(install_id, expires_at);
CREATE TABLE IF NOT EXISTS update_status (
    install_id      TEXT PRIMARY KEY,
    updated_at      TEXT NOT NULL,
    updater_version TEXT NOT NULL DEFAULT '',
    version         TEXT NOT NULL DEFAULT '',
    build_seq       INTEGER NOT NULL DEFAULT 0,
    app_running     INTEGER NOT NULL DEFAULT 0,
    idle            INTEGER,
    last_outcome    TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS update_reports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    install_id   TEXT NOT NULL,
    nonce        TEXT NOT NULL DEFAULT '',
    outcome      TEXT NOT NULL,
    terminal     INTEGER NOT NULL DEFAULT 0,
    detail       TEXT NOT NULL DEFAULT '',
    from_version TEXT NOT NULL DEFAULT '',
    to_version   TEXT NOT NULL DEFAULT '',
    at           INTEGER NOT NULL DEFAULT 0,
    received_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_upd_reports_nonce ON update_reports(install_id, nonce);
-- One install put into fuller reporting for a limited time (a firm in trouble).
CREATE TABLE IF NOT EXISTS install_diag (
    install_id TEXT PRIMARY KEY,
    until      INTEGER NOT NULL,
    set_at     INTEGER NOT NULL,
    note       TEXT NOT NULL DEFAULT ''
);
