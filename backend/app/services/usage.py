"""
Reading the local usage ledger.

WHAT THIS EXISTS TO FIX. The only usage view was the control plane's, and it
showed `team_8814a57647 · 5 runs · 700,287 tokens`. An opaque id is not an
answer to "which team is spending this" — somebody had to go and look it up,
every time. Worse, that view was cumulative across every firm on the Worker, so
a firm could never see their own figures at all.

NAMES ARE JOINED AT READ TIME, NOT STORED. The ledger holds ids. Renaming a
team therefore renames it everywhere, including in last month's figures, which
is what a person expects — they renamed the team, they did not create a new one.

A DELETED TEAM OR MEMBER STILL COUNTS. Their rows stay, and the join simply
finds no name, so it reads "Removed team" rather than disappearing. Usage that
vanishes when someone leaves makes a month's total stop reconciling, and nobody
can work out why.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from app.core import settings as _settings
from app.storage import db

# What each event actually is, in the firm's language. The raw names are the
# app's vocabulary, not an adviser's.
EVENT_LABELS = {
    "chat.message": "Chat",
    "soa.chat": "SoA drafting",
    "roa.chat": "Record of advice drafting",
    "strategy.run": "Strategy options",
    "fixes.run": "Ready fixes and requests",
    "compliance.chat": "Compliance chat",
    "compliance.review": "Compliance review",
    "compliance.comprehension": "Compliance document reading",
    "review.run": "Initial review",
    "extraction.run": "Extraction",
    "prepare.run": "Document preparation",
    "telemetry.test": "Connection test",
}


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")


def _totals_row(r) -> dict:
    tin, tout = r["tokens_in"] or 0, r["tokens_out"] or 0
    return {
        "runs": r["runs"] or 0,
        "failed": r["failed"] or 0,
        "cancelled": r["cancelled"] or 0,
        "tokens_in": tin,
        "tokens_out": tout,
        "tokens": tin + tout,
        "cached_tokens": r["cached"] or 0,
        "reasoning_tokens": r["reasoning"] or 0,
        # Seconds, not milliseconds. Nobody reads 577000.
        "seconds": round((r["ms"] or 0) / 1000),
    }


_AGG = """
  COUNT(*)                                   AS runs,
  SUM(CASE WHEN ok = 0 AND IFNULL(error,'') <> 'cancelled' THEN 1 ELSE 0 END) AS failed,
  SUM(CASE WHEN json_extract(IFNULL(meta,'{}'),'$.cat') = 'cancelled' THEN 1 ELSE 0 END) AS cancelled,
  SUM(tokens_in)        AS tokens_in,
  SUM(tokens_out)       AS tokens_out,
  SUM(cached_tokens)    AS cached,
  SUM(reasoning_tokens) AS reasoning,
  SUM(ms)               AS ms
"""


def firm_totals(days: int = 30) -> dict:
    """Everything this installation has spent. The number an owner wants first."""
    cx = db.conn()
    row = cx.execute(f"SELECT {_AGG} FROM usage_events WHERE day >= ? AND event <> 'app.problem'",
                     (_since(days),)).fetchone()
    out = _totals_row(row)
    out["people"] = cx.execute(
        "SELECT COUNT(DISTINCT user_id) AS n FROM usage_events WHERE day >= ? AND event <> 'app.problem'",
        (_since(days),)).fetchone()["n"] or 0
    out["teams"] = cx.execute(
        "SELECT COUNT(DISTINCT team_id) AS n FROM usage_events WHERE day >= ? AND event <> 'app.problem'",
        (_since(days),)).fetchone()["n"] or 0
    return out


def by_team_and_task(days: int = 30) -> dict:
    """Tokens per team, broken down by the four tasks.

    Returns {team_id_or_None: {event_name: {...totals}}}.

    THIS EXISTS SO THAT "WHICH TEAM COSTS WHAT" IS ANSWERED WHERE TEAMS ARE
    MANAGED. It used to be answerable only on a separate usage page and only in
    aggregate, so the two questions an owner actually asks together — who is in
    this team, and what is it spending — lived on different screens with
    different groupings.

    A team with no usage is absent rather than zero-filled: the caller knows the
    full list of teams and the ones missing here are the quiet ones.
    """
    rows = db.conn().execute(f"""
        SELECT team_id, event, {_AGG}
          FROM usage_events
         WHERE day >= ? AND event <> 'app.problem'
         GROUP BY team_id, event
    """, (_since(days),)).fetchall()

    out: dict = {}
    for r in rows:
        out.setdefault(r["team_id"], {})[r["event"]] = {
            "label": EVENT_LABELS.get(r["event"], r["event"]),
            **_totals_row(r),
        }
    return out


def rates() -> dict:
    """The supplier's prices, per million tokens.

    Handed down on every heartbeat and cached locally, so the figure a firm sees
    on their own usage page comes from the same place their invoice does. A rate
    typed into two systems is two rates, and the day they drift is the day a
    bill is argued over.

    Zeroes when unset rather than a plausible default: a made-up price on a
    firm's screen is worse than an obvious blank, because nobody questions a
    number that looks reasonable.
    """
    import json as _j

    from app.services.telemetry import RATES_KEY
    raw = _settings.get(RATES_KEY)
    zero = {"input": 0.0, "output": 0.0, "cached": 0.0}
    out = {"extraction": dict(zero), "review": dict(zero), "soa": dict(zero),
           "chat": dict(zero), "compliance": dict(zero),
           "compliance_chat": dict(zero), "compliance_comprehension": dict(zero),
           "strategy": dict(zero), "fixes": dict(zero), "currency": "USD"}
    try:
        if raw:
            out.update(_j.loads(raw))
    except Exception:                               # noqa: BLE001
        pass
    return out


# Which rate card each task is billed on.
_EVENT_TASK = {"extraction.run": "extraction", "review.run": "review",
               "soa.chat": "soa", "roa.chat": "roa", "chat.message": "chat",
               "compliance.chat": "compliance_chat", "compliance.review": "compliance",
               "compliance.comprehension": "compliance_comprehension",
               "strategy.run": "strategy", "fixes.run": "fixes"}


def cost_of(row: dict, r: Optional[dict] = None) -> float:
    """What one run costs at the supplier's rates.

    Two things are deliberately NOT charged twice.

    Cached tokens are priced at the cached rate and not also as input; charging
    both would bill the same token twice and the discount a cache represents
    would vanish.

    Reasoning tokens are not charged at all, because providers report them as a
    SUBSET of completion_tokens rather than in addition. They are already inside
    the output figure, and pricing them again would inflate every bill that used
    a reasoning model — which is all four tasks.
    """
    r = r or rates()
    # PER TASK. An SoA turn is ~172,000 tokens of bound context and a chat turn
    # ~56; one blended rate has to be wrong for both. Falls back to the old
    # single-card shape so an install still holding it keeps pricing rather
    # than quietly costing every run at zero.
    task = _EVENT_TASK.get(str(row.get("event") or ""))
    card = r.get(task)
    if task in ("roa", "strategy", "fixes") and not (isinstance(card, dict) and any(card.values())):
        card = r.get("soa")              # no rate of its own yet: priced as an SoA turn
    if not isinstance(card, dict):
        card = r if any(k in r for k in ("input", "output", "cached")) else {}
    r = card
    per_m = 1_000_000.0
    plain_in = max(0, (row.get("tokens_in") or 0) - (row.get("cached") or
                                                     row.get("cached_tokens") or 0))
    return round(
        plain_in * (r.get("input") or 0) / per_m
        + (row.get("tokens_out") or 0) * (r.get("output") or 0) / per_m
        + (row.get("cached") or row.get("cached_tokens") or 0)
          * (r.get("cached") or 0) / per_m,
        4)


def by_team(days: int = 30) -> list[dict]:
    cx = db.conn()
    rows = cx.execute(f"""
        SELECT u.team_id, {_AGG},
               COUNT(DISTINCT u.user_id) AS people,
               t.name AS team_name
          FROM usage_events u
          LEFT JOIN teams t ON t.team_id = u.team_id
         WHERE u.day >= ? AND u.event <> 'app.problem'
         GROUP BY u.team_id
         ORDER BY (SUM(u.tokens_in) + SUM(u.tokens_out)) DESC
    """, (_since(days),)).fetchall()
    return [{
        "team_id": r["team_id"],
        # The id is kept alongside the name — support conversations still
        # happen in ids, and a name alone cannot be looked up on disk.
        # NULL team means the OWNER, not a mistake. An owner belongs to no
        # team by design — create_user() forces it — so their work is reported
        # with no team id and shown on its own line. "No team" read like data
        # that had gone wrong; it is the firm's principal.
        "name": r["team_name"] or ("Removed team" if r["team_id"] else "Owner"),
        "exists": r["team_name"] is not None,
        "people": r["people"] or 0,
        **_totals_row(r),
    } for r in rows]


def by_member(days: int = 30, team_id: Optional[str] = None) -> list[dict]:
    cx = db.conn()
    where = "WHERE u.day >= ? AND u.event <> 'app.problem'"
    args: list = [_since(days)]
    if team_id:
        where += " AND u.team_id = ?"
        args.append(team_id)
    rows = cx.execute(f"""
        SELECT u.user_id, u.team_id, {_AGG},
               s.display_name, s.username, t.name AS team_name
          FROM usage_events u
          LEFT JOIN users s ON s.user_id = u.user_id
          LEFT JOIN teams t ON t.team_id = u.team_id
         {where}
         GROUP BY u.user_id
         ORDER BY (SUM(u.tokens_in) + SUM(u.tokens_out)) DESC
    """, args).fetchall()
    return [{
        "user_id": r["user_id"],
        "name": r["display_name"] or r["username"] or "Removed person",
        "exists": r["display_name"] is not None or r["username"] is not None,
        "team_id": r["team_id"],
        "team_name": r["team_name"] or ("Removed team" if r["team_id"] else "—"),
        **_totals_row(r),
    } for r in rows]


def by_activity(days: int = 30, team_id: Optional[str] = None) -> list[dict]:
    cx = db.conn()
    where = "WHERE day >= ? AND event <> 'app.problem'"
    args: list = [_since(days)]
    if team_id:
        where += " AND team_id = ?"
        args.append(team_id)
    rows = cx.execute(f"""
        SELECT event, {_AGG} FROM usage_events {where}
         GROUP BY event
         ORDER BY (SUM(tokens_in) + SUM(tokens_out)) DESC
    """, args).fetchall()
    return [{
        "event": r["event"],
        "label": EVENT_LABELS.get(r["event"], r["event"]),
        **_totals_row(r),
    } for r in rows]


def by_model(days: int = 30, team_id: Optional[str] = None) -> list[dict]:
    """Which models the money went to. The lever a firm can actually pull."""
    cx = db.conn()
    where = "WHERE day >= ? AND event <> 'app.problem' AND IFNULL(model,'') <> ''"
    args: list = [_since(days)]
    if team_id:
        where += " AND team_id = ?"
        args.append(team_id)
    rows = cx.execute(f"""
        SELECT model, {_AGG} FROM usage_events {where}
         GROUP BY model
         ORDER BY (SUM(tokens_in) + SUM(tokens_out)) DESC
    """, args).fetchall()
    return [{"model": r["model"], **_totals_row(r)} for r in rows]


def daily(days: int = 30, team_id: Optional[str] = None) -> list[dict]:
    """A row per day, so a spike has a date attached to it."""
    cx = db.conn()
    where = "WHERE day >= ? AND event <> 'app.problem'"
    args: list = [_since(days)]
    if team_id:
        where += " AND team_id = ?"
        args.append(team_id)
    rows = cx.execute(f"""
        SELECT day, {_AGG} FROM usage_events {where}
         GROUP BY day ORDER BY day
    """, args).fetchall()
    return [{"day": r["day"], **_totals_row(r)} for r in rows]


def recent_failures(days: int = 30, limit: int = 20,
                    team_id: Optional[str] = None) -> list[dict]:
    """What went wrong lately, named. Usually the most actionable thing here."""
    cx = db.conn()
    where = "WHERE u.day >= ? AND u.event <> 'app.problem' AND u.ok = 0"
    args: list = [_since(days)]
    if team_id:
        where += " AND u.team_id = ?"
        args.append(team_id)
    rows = cx.execute(f"""
        SELECT u.ts, u.event, u.error, u.meta, u.model, u.team_id, u.user_id,
               s.display_name, s.username, t.name AS team_name
          FROM usage_events u
          LEFT JOIN users s ON s.user_id = u.user_id
          LEFT JOIN teams t ON t.team_id = u.team_id
         {where}
         ORDER BY u.id DESC LIMIT ?
    """, args + [limit]).fetchall()
    return [{
        "ts": r["ts"],
        "event": r["event"],
        "label": EVENT_LABELS.get(r["event"], r["event"]),
        "error": r["error"],
        "cancelled": '"cat": "cancelled"' in (r["meta"] or "") or '"cat":"cancelled"' in (r["meta"] or ""),
        "model": r["model"],
        "who": r["display_name"] or r["username"] or "Removed person",
        "team": r["team_name"] or "—",
    } for r in rows]
