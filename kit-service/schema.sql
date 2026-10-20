-- Control plane schema. Run once with:
--   wrangler d1 execute paraplanner-control --remote --file=schema.sql
--
-- WHAT LIVES HERE, AND WHAT DELIBERATELY DOES NOT
-- Here: which installations exist, which licence each holds, what version they
-- run, and how many tokens each team and user consumed.
-- Not here, ever: client names, case names, file names, message text, prompts,
-- completions, or anything a firm's own client could be identified from. Those
-- stay on the firm's machine. This side answers "who is using what and what did
-- it cost", and that needs counts, not content.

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
    day               TEXT NOT NULL,   -- YYYY-MM-DD, so daily rollups need no date maths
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
    kit_version       TEXT
);

-- The three questions actually asked of this table: how is one install doing,
-- what happened on a given day, and which feature is being used.
CREATE INDEX IF NOT EXISTS idx_events_install_day ON events(install_id, day);
CREATE INDEX IF NOT EXISTS idx_events_day ON events(day);
CREATE INDEX IF NOT EXISTS idx_events_event ON events(event);

-- The app version installs are told to upgrade to. One row, id = 1.
CREATE TABLE IF NOT EXISTS release_channel (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    app_version   TEXT NOT NULL,
    notes         TEXT NOT NULL DEFAULT '',
    updated_at    TEXT NOT NULL
);
