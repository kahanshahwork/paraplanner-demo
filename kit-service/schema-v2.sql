-- Control plane, part two: WHO is licensed, WHICH machines they run on, and
-- what the ids in `events` actually refer to.
--
-- Run after schema.sql, and safe to run again:
--   wrangler d1 execute paraplanner-control --remote --file=schema-v2.sql
--
-- WHAT CHANGED AND WHY
-- The first schema could say "install ins_d94c… used 700,287 tokens". It could
-- not say which firm that was, which machine it ran on, or whether that machine
-- was meant to have a licence at all. One licence key on five PCs looked
-- exactly like one licence key on one PC, because install_id lives in a file
-- and a file can be copied.

-- Every licence issued. KV still holds the hash for the fast auth check on the
-- kit path; this is the queryable copy, so the admin screens can join a firm to
-- its machines and its usage without walking a KV namespace.
CREATE TABLE IF NOT EXISTS licences (
    licence_hash  TEXT PRIMARY KEY,
    firm          TEXT NOT NULL DEFAULT '',
    note          TEXT NOT NULL DEFAULT '',
    -- One machine by default. A firm runs ONE host; colleagues reach it over
    -- the office network through a browser and never fetch a kit themselves.
    -- So a second machine on the same key is a real event, not normal growth.
    seats         INTEGER NOT NULL DEFAULT 1,
    status        TEXT NOT NULL DEFAULT 'active',
    issued_at     TEXT NOT NULL,
    revoked_at    TEXT
);

-- One row per MACHINE, not per installation.
CREATE TABLE IF NOT EXISTS machines (
    fingerprint    TEXT PRIMARY KEY,
    licence_hash   TEXT NOT NULL DEFAULT '',
    install_id     TEXT NOT NULL DEFAULT '',
    firm           TEXT NOT NULL DEFAULT '',
    hostname       TEXT NOT NULL DEFAULT '',
    os             TEXT NOT NULL DEFAULT '',
    app_version    TEXT NOT NULL DEFAULT '',
    -- pending  : seen, not yet allowed. Gets no kits.
    -- active   : approved by the supplier.
    -- blocked  : approved once, stopped since.
    status         TEXT NOT NULL DEFAULT 'pending',
    reason         TEXT,
    first_seen     TEXT NOT NULL,
    last_seen      TEXT NOT NULL,
    approved_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_machines_licence ON machines(licence_hash);
CREATE INDEX IF NOT EXISTS idx_machines_status  ON machines(status);

-- The names behind the ids in `events`. Sent by each install on its heartbeat.
-- STAFF ONLY. A team name and an adviser's name belong to the licensee and are
-- what makes a usage screen readable. Client names, case names and document
-- names are not sent here, and no column exists for them.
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
