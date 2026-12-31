"""
The control tables: who exists, which team they belong to, and what they may see.

WHY SQLITE AND NOT JSON FILES
Everything else in this app is JSON on disk, and for a single-user desktop tool
that was right. It stops being right the moment two people share a host: two
browsers approving findings at the same second both read a file, both edit their
copy, and the second write silently discards the first. Accounts and permissions
are exactly the data where that cannot be tolerated — a lost write there means a
user who still has access after being removed.

SQLite gives real transactions and a real unique constraint on a username,
without installing or administering a database service on a machine in an
advice office. WAL mode lets many readers run alongside a writer, which matches
the shape here: constant reads to authorise requests, rare writes.

WHAT IS AND IS NOT IN HERE
In: users, teams, advisors, sessions. Small, security-critical, changes rarely.
Out: clients, cases, CCMs, reviews. Those still live as JSON files and still
work. Moving them is a separate migration with real risk, and doing accounts
first means team isolation can be built and tested without touching a single
case file.

THE OWNERSHIP CHAIN IS ALREADY THERE
A client record carries advisor_id, and a case belongs to a client. So one new
link — advisor to team — makes everything below it inherit a team. That is why
`advisors` is the only existing entity that had to move in here now.
"""
from __future__ import annotations

import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

from app.core.settings import DATA_ROOT
from app.storage import vault

DB_PATH = DATA_ROOT / "control.db"

# How long a login lasts. Long enough that a paraplanner is not logging in
# twice a day, short enough that a removed user's open session does not
# outlive their employment by a month. (A session also ends after 12 hours with
# no request at all -- see auth.SESSION_IDLE.)
SESSION_DAYS = 14

_local = threading.local()

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS teams (
    team_id     TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    user_id       TEXT PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name  TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    -- NULL team is legal for exactly one role: owner. An owner is not a member
    -- of a team, they are above all of them.
    team_id       TEXT REFERENCES teams(team_id) ON DELETE RESTRICT,
    role          TEXT NOT NULL CHECK (role IN ('member','team_admin','owner')),
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
    created_at    TEXT NOT NULL,
    last_login_at TEXT,
    -- 1 after somebody ELSE set this password: it is a temporary one and the
    -- person must choose their own before the app opens.
    must_change   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS advisors (
    advisor_id  TEXT PRIMARY KEY,
    -- The link that gives every client and case below it a team. NOT NULL and
    -- RESTRICT on delete: an advisor with no team would own clients no session
    -- could ever reach, which looks exactly like data loss.
    team_id     TEXT NOT NULL REFERENCES teams(team_id) ON DELETE RESTRICT,
    name        TEXT NOT NULL,
    email       TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'active',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_advisors_team ON advisors(team_id);

CREATE TABLE IF NOT EXISTS sessions (
    token       TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    -- Which team an OWNER is currently working in. An owner belongs to no team,
    -- so without this they had to name one on every single request; the app
    -- answered 400 to everything the moment a second team existed, and the
    -- person who owns the firm was locked out of their own data by adding a
    -- team. Held on the session rather than sent by the browser, so it cannot
    -- be used to reach a team the user is not entitled to.
    active_team_id TEXT REFERENCES teams(team_id) ON DELETE SET NULL,
    -- When this session last made a request, for the idle limit (auth.SESSION_IDLE).
    -- Written at most every few minutes, not on every request. NO INDEX on it in
    -- this script: an older database gets the column from ensure_columns(), which
    -- runs AFTER this script -- see upgrade_test.py for why that order matters.
    last_seen   TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

-- Usage, kept HERE as well as reported outward.
--
-- Everything the firm spends already passed through telemetry.record(), and
-- telemetry only ever sent it away: with no control plane configured — which is
-- every development machine and every install before its licence is entered —
-- the numbers simply evaporated. A firm could not answer "what did this month
-- cost" from their own installation.
--
-- Ids, not names. The names live in teams and users and are joined at read
-- time, so renaming a team does not rewrite history, and a deleted member's
-- past usage still counts toward the firm's total instead of vanishing.
--
-- NO CLIENT DATA. Same allowlist as the outbound events: counts, ids, model,
-- duration. Never a client name, a case name, a file name or any text.
CREATE TABLE IF NOT EXISTS usage_events (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  ts              TEXT    NOT NULL,      -- ISO-8601 UTC
  day             TEXT    NOT NULL,      -- YYYY-MM-DD, for cheap grouping
  event           TEXT    NOT NULL,      -- chat.message, soa.chat, review.run…
  team_id         TEXT,
  user_id         TEXT,
  role            TEXT,
  model           TEXT,
  tokens_in       INTEGER NOT NULL DEFAULT 0,
  tokens_out      INTEGER NOT NULL DEFAULT 0,
  reasoning_tokens INTEGER NOT NULL DEFAULT 0,
  cached_tokens   INTEGER NOT NULL DEFAULT 0,
  ms              INTEGER NOT NULL DEFAULT 0,
  ok              INTEGER NOT NULL DEFAULT 1,
  error           TEXT,
  res_version     TEXT,
  sent_at         TEXT,             -- NULL until the control plane has it
  meta            TEXT              -- JSON, a few counts about HOW a run went
);
CREATE INDEX IF NOT EXISTS idx_usage_day  ON usage_events(day);
-- WHAT HAS BEEN REPORTED, AND WHAT HAS NOT. NULL means unsent.
--
-- Reporting used to run from an in-memory queue whose sender threw a batch away
-- on any failure — thirty flaky seconds, a Worker restart, or closing the app
-- within the flush window, and the events were gone with nothing to replay
-- from. This column turns the ledger the app ALREADY keeps into the send queue,
-- so a failed send costs a retry rather than the record.
--
-- THE PARTIAL INDEX ON sent_at IS NOT DEFINED HERE, AND THAT IS DELIBERATE.
--
-- init_db() runs this whole script on EVERY start, including on a database that
-- already exists. There, CREATE TABLE IF NOT EXISTS does nothing at all — the
-- table keeps whatever columns it was created with — so an index in this script
-- referring to sent_at fails with "no such column: sent_at" and takes the whole
-- application down at startup. Which is exactly what it did.
--
-- It looked correct because a FRESH database creates the table from the
-- definition above, sent_at included, and every test used a fresh temporary
-- folder. The only machine that could ever hit it was one being upgraded.
--
-- The index is created in ensure_columns() instead, which runs after the column
-- is guaranteed to be there.
CREATE INDEX IF NOT EXISTS idx_usage_team ON usage_events(team_id, day);
CREATE INDEX IF NOT EXISTS idx_usage_user ON usage_events(user_id, day);

-- Two rare records sent to the supplier: terms accepted and password reset
-- requested. Opaque ids only. sent_at NULL means not yet delivered.
CREATE TABLE IF NOT EXISTS ops_events (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  ts        TEXT NOT NULL,           -- ISO-8601 UTC
  kind      TEXT NOT NULL,           -- terms.accepted, password.reset
  team_id   TEXT,
  user_id   TEXT,
  role      TEXT,
  ok        INTEGER NOT NULL DEFAULT 1,
  detail    TEXT,                    -- small JSON, scrubbed
  sent_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_ops_unsent ON ops_events(id) WHERE sent_at IS NULL;

-- Who accepted which version of the terms of use, and when. One row per person
-- per version, so a new version asks everyone again and the old acceptances stay
-- on record.
CREATE TABLE IF NOT EXISTS terms_acceptance (
    user_id     TEXT NOT NULL,
    version     TEXT NOT NULL,
    accepted_at TEXT NOT NULL,
    PRIMARY KEY (user_id, version)
);

-- The firm owner's forgotten-password requests made on THIS install. The secret
-- that proves a browser is the one that asked is kept only as a hash.
CREATE TABLE IF NOT EXISTS password_resets (
    request_id TEXT PRIMARY KEY,
    nonce_hash TEXT NOT NULL,
    code       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at    TEXT
);
"""


# WHEN THE PASSPHRASE LOCK IS ON, SQLite cannot be given a file: it would write it readable.
# The database is then held in memory, shared by every thread's connection, and saved locked
# (control.db.locked) after every change.
_MEMORY = "file:/paraiq-control?vfs=memdb"
LOCKED_PATH = DATA_ROOT / "control.db.locked"
_keeper: sqlite3.Connection | None = None
_open_connections: list[sqlite3.Connection] = []
_generation = 0
_saving = threading.RLock()


class _Saved(sqlite3.Connection):
    """A connection to the in-memory database: a commit is saved to disk, locked."""

    def commit(self) -> None:
        changed = self.in_transaction
        super().commit()
        if changed:
            _persist()


def _image(c: sqlite3.Connection) -> bytes:
    if hasattr(c, "serialize"):
        return b"IMG1" + bytes(c.serialize())
    return b"SQL1" + "\n".join(c.iterdump()).encode("utf-8")


def _persist() -> None:
    with _saving:
        if _keeper is not None and vault.key() is not None:
            vault.write_sealed(LOCKED_PATH, _image(_keeper))


def _configure(c: sqlite3.Connection) -> sqlite3.Connection:
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.execute("PRAGMA busy_timeout = 10000")
    return c


def _fill(target: sqlite3.Connection, image: bytes) -> None:
    if image.startswith(b"IMG1"):
        source = sqlite3.connect(":memory:")
        source.deserialize(image[4:])
        source.backup(target)
        source.close()
    else:
        target.executescript(image[4:].decode("utf-8"))


def _memory() -> sqlite3.Connection:
    global _keeper
    with _saving:
        if _keeper is None:
            if vault.key() is None:
                raise vault.Locked("ParaIQ is locked.")
            keeper = sqlite3.connect(_MEMORY, uri=True, check_same_thread=False)
            if LOCKED_PATH.exists():
                _fill(keeper, vault.read_plain(LOCKED_PATH))
            _keeper = keeper
    c = _configure(sqlite3.connect(_MEMORY, uri=True, timeout=15, check_same_thread=False, factory=_Saved))
    _open_connections.append(c)
    return c


def _forget() -> None:
    """On locking and unlocking: drop every connection, so nothing stays open behind the lock."""
    global _keeper, _generation
    with _saving:
        _generation += 1
        for c in _open_connections + ([_keeper] if _keeper else []):
            try:
                c.close()
            except sqlite3.Error:
                pass
        _open_connections.clear()
        _keeper = None


def _convert(_key: bytes) -> None:
    """Move the readable database into the locked one."""
    if LOCKED_PATH.exists() or not DB_PATH.exists():
        pass
    else:
        source = sqlite3.connect(DB_PATH)
        source.execute("PRAGMA journal_mode = DELETE")      # folds the -wal file back in
        target = sqlite3.connect(":memory:")
        source.backup(target)
        vault.write_sealed(LOCKED_PATH, _image(target))
        check = sqlite3.connect(":memory:")
        _fill(check, vault.read_plain(LOCKED_PATH))
        same = list(check.iterdump()) == list(source.iterdump())
        for c in (source, target, check):
            c.close()
        if not same:
            vault.unlink_quietly(LOCKED_PATH)
            raise vault.LockError("The accounts database didn't lock correctly. The copy from before is untouched.")
    for suffix in ("", "-wal", "-shm", "-journal"):
        vault.unlink_quietly(DB_PATH.with_name(DB_PATH.name + suffix))


vault.converter(_convert)
vault.on_change(_forget)


def _connect() -> sqlite3.Connection:
    if vault.enabled():
        return _memory()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
    _open_connections.append(conn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    # A writer holding the lock should make others WAIT, not fail. Without this,
    # two people saving at the same instant produce "database is locked" for one
    # of them — a failure a paraplanner can do nothing about and would report as
    # the app being broken.
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def conn() -> sqlite3.Connection:
    """One connection per thread. SQLite connections are not thread-safe, and
    FastAPI serves sync endpoints from a pool of reused threads."""
    existing = getattr(_local, "conn", None)
    if existing is None or getattr(_local, "generation", None) != _generation:
        existing = _connect()
        _local.conn = existing
        _local.generation = _generation
    return existing


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    """A write transaction. Commits on success, rolls back on any exception."""
    c = conn()
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise


def init_db() -> None:
    """Create the schema. Safe to run on every start."""
    c = conn()
    c.executescript(SCHEMA)
    c.commit()
    if vault.enabled():
        _persist()


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def session_expiry() -> str:
    return (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).isoformat()


def has_any_user() -> bool:
    """Is this a fresh install?

    The signup page is open only while this is False, and seals itself the
    moment the first owner exists. Any other rule means anyone who can reach
    the app over the office LAN can create themselves an account.
    """
    return conn().execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def ensure_columns() -> None:
    """Add columns a previous version of the schema did not have.

    CREATE TABLE IF NOT EXISTS does nothing to a table that already exists, so
    an install created before a column was added would never receive it and
    every query naming it would fail. Cheap enough to run on every start.
    """
    c = conn()
    have = {r["name"] for r in c.execute("PRAGMA table_info(sessions)")}
    if "active_team_id" not in have:
        c.execute("ALTER TABLE sessions ADD COLUMN active_team_id TEXT")
        c.commit()
    if "last_seen" not in have:
        c.execute("ALTER TABLE sessions ADD COLUMN last_seen TEXT")
        c.commit()

    have = {r["name"] for r in c.execute("PRAGMA table_info(users)")}
    if "must_change" not in have:
        c.execute("ALTER TABLE users ADD COLUMN must_change INTEGER NOT NULL DEFAULT 0")
        c.commit()

    have = {r["name"] for r in c.execute("PRAGMA table_info(usage_events)")}
    if "res_version" not in have:
        older = sorted(n for n in have if n.endswith("_version"))
        if older:
            c.execute(f'ALTER TABLE usage_events RENAME COLUMN "{older[0]}" TO res_version')
        else:
            c.execute("ALTER TABLE usage_events ADD COLUMN res_version TEXT")
        c.commit()
        have = {r["name"] for r in c.execute("PRAGMA table_info(usage_events)")}
    if "sent_at" not in have:
        c.execute("ALTER TABLE usage_events ADD COLUMN sent_at TEXT")
        # EVERYTHING ALREADY ON DISK IS MARKED SENT, and that is a deliberate
        # loss. An install upgrading to this version may hold months of local
        # events that were never reported — including, on at least one machine,
        # every run it has ever done. Replaying them would post history with
        # today's timestamps in the request and yesterday's in the rows, against
        # a control plane sized for a trickle.
        #
        # The honest trade: history stays local and visible on the firm's own
        # usage page, and reporting starts clean from the upgrade. What matters
        # is that nothing is lost from here on.
        c.execute("UPDATE usage_events SET sent_at = 'pre-upgrade' "
                  "WHERE sent_at IS NULL")

    # HOW A RUN WENT, not what it was about: provider, generation id, finish
    # reason, time to first token, document and parameter counts. Added in
    # 0.7.14 so "why was this run slow?" can be answered from the run itself.
    if "meta" not in have:
        c.execute("ALTER TABLE usage_events ADD COLUMN meta TEXT")

    # OUTSIDE the "if the column is missing" branch, on purpose. A fresh
    # database is created with sent_at already present, so it never enters that
    # branch — and an index created only in there would exist on upgraded
    # installations and be missing on new ones. The sender's query would then
    # be fast for a firm that upgraded and a full scan for a firm that did not,
    # which is the sort of difference nobody notices until a table is large.
    c.execute("CREATE INDEX IF NOT EXISTS idx_usage_unsent "
              "ON usage_events(id) WHERE sent_at IS NULL")
    c.commit()


def oldest_team() -> Optional[str]:
    """The first team the firm ever made — the sane default for an owner.

    After migration that is "Default", which holds everything that existed
    before teams did. Deterministic, so an owner's view does not change under
    them when somebody adds a team.
    """
    row = conn().execute(
        "SELECT team_id FROM teams ORDER BY created_at, team_id LIMIT 1").fetchone()
    return row["team_id"] if row else None
