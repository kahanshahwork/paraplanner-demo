"""
Which cases were worked on most recently.

THE RULE. "Worked on" is read from what the case's own files record, not from a
separate log that every screen would have to remember to update. A case is as
recent as the newest of: a document uploaded or removed, documents prepared, an
extraction, the saved (verified) picture, an initial review, an SoA generated, a
chat about it. The newest one also says WHAT was done, so a row can read
"Ran an initial review · 10:58".

WHY FILE TIMES. Every one of those actions already writes a file. Reading their
modification times means cases worked on before this existed are ranked correctly
from day one, and there is no second record to drift out of step with the first.

SCOPE. Exactly the cases a session may already see: its own team's, or — for an
owner asking for it — every team's. This module is given the teams to read and
never decides that itself.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from app.core.config import DEFAULT_FIRM
from app.storage import paths
from app.storage.chat_store import ChatRepo
from app.storage.repositories import CaseRepo, ClientRepo

# (path relative to the case folder, what was done). A folder is judged by its
# newest file.
SIGNS = (
    ("uploads", "Uploaded or removed documents"),
    ("render_manifest.json", "Prepared documents"),
    ("extraction.json", "Ran an extraction"),
    ("ccm/current.json", "Saved the verified picture"),
    ("review.json", "Ran an initial review"),
    ("ccm/snapshots", "Generated an SoA"),
)


def _mtime(path: Path) -> Optional[float]:
    try:
        if path.is_dir():
            # The newest FILE in it — not the folder's own time, which is set when
            # a case is created (its uploads folder is made empty, on the spot)
            # and would make every new case look freshly worked on. Removing a
            # document also rewrites the case's render manifest, which is judged
            # separately, so nothing is lost by ignoring the folder itself.
            times = [p.stat().st_mtime for p in path.iterdir() if p.is_file()]
            return max(times) if times else None
        return path.stat().st_mtime if path.exists() else None
    except OSError:
        return None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _parse(stamp: Optional[str]) -> Optional[float]:
    if not stamp:
        return None
    try:
        d = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.timestamp()
    except ValueError:
        return None


def last_activity(case_dir: Path) -> tuple[Optional[float], Optional[str]]:
    """→ (timestamp, what) for one case folder, from its own files."""
    best: tuple[Optional[float], Optional[str]] = (None, None)
    for rel, what in SIGNS:
        t = _mtime(case_dir / rel)
        if t is not None and (best[0] is None or t > best[0]):
            best = (t, what)
    return best


def recent_cases(teams: Iterable[dict], limit: int = 5, firm: str = DEFAULT_FIRM) -> list[dict]:
    """`teams` is a list of {"team_id", "name"}. → the `limit` most recently
    worked-on cases across them, newest first."""
    rows: list[dict] = []
    for t in teams:
        team_id = t["team_id"]
        clients = {c.client_id: c for c in ClientRepo(team_id, firm).list()}
        cases = {}
        for cid in clients:
            for case in CaseRepo(team_id, firm).list(cid):
                cases[case.case_id] = case
        # chats bound to a case count as working on it
        chat_at: dict[str, float] = {}
        try:
            for ch in ChatRepo(team_id, firm).list():
                ts = _parse(ch.get("updated_at"))
                if ch.get("case_id") and ts is not None:
                    chat_at[ch["case_id"]] = max(chat_at.get(ch["case_id"], 0.0), ts)
        except Exception:                                   # noqa: BLE001
            pass

        for case in cases.values():
            cdir = paths.case_dir(firm, team_id, case.client_id, case.case_id)
            ts, what = last_activity(cdir)
            cts = chat_at.get(case.case_id)
            if cts is not None and (ts is None or cts > ts):
                ts, what = cts, "Chatted about the case"
            if ts is None:
                # nothing but the case record: when it was made, or last touched
                ts = _parse(case.updated_at) or _parse(case.created_at)
                what = "Created the case"
            if ts is None:
                continue
            client = clients.get(case.client_id)
            rows.append({
                "client_id": case.client_id,
                "client_name": client.display_name if client else "—",
                "case_id": case.case_id,
                "case_name": case.name,
                "year": case.year,
                "created_at": case.created_at,
                "status": case.status,
                "what": what,
                "at": _iso(ts),
                "team_id": team_id,
                "team_name": t.get("name"),
                "_ts": ts,
            })
    rows.sort(key=lambda r: r["_ts"], reverse=True)
    for r in rows:
        r.pop("_ts", None)
    return rows[:max(1, min(int(limit), 20))]
