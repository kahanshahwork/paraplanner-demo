"""When a case started afresh.

Approving a picture that came from a fresh reading starts a new round on the case.
Reviews, drafts, compliance results, set-aside queries and strategy results from before
that reading stay in history and can be opened, but nothing in the new round reads them:
they are not sent to a model and their questions are not listed or counted. Adding
documents to the picture continues the round. Practice answers belong to the firm, not
to a case, and are kept.

The round starts at the time of the fresh reading, not of the approval, so a review run
on the new draft before it was approved belongs to the new round.
"""
from __future__ import annotations

from app.core.config import DEFAULT_FIRM
from app.storage import disk, paths


def _file(team: str, client_id: str, case_id: str):
    return paths.case_dir(DEFAULT_FIRM, team, client_id, case_id) / "round.json"


def _fresh_reading(team: str, client_id: str, case_id: str, before: str = "") -> str:
    """When the newest finished fresh reading was made, or "". """
    from app.services import run_history
    for run in run_history.list_runs("extraction", team, client_id, case_id):
        if run["ok"] and run["mode"] == "fresh" and (not before or run["at"] <= before):
            return run["at"]
    return ""


def since(team: str, client_id: str, case_id: str) -> str:
    """The time the current round started, or "" where the case has only ever had one."""
    held = disk.read_json(_file(team, client_id, case_id), default=None)
    if isinstance(held, dict):
        return str(held.get("since") or "")
    # A case approved before rounds were recorded: the fresh reading its approved
    # picture came from is the newest one made before that approval.
    from app.storage.repositories import CCMRepo
    saved_at = str((CCMRepo(team).get_current(client_id, case_id) or {}).get("_saved_at") or "")
    return _fresh_reading(team, client_id, case_id, before=saved_at) if saved_at else ""


def on_save(team: str, client_id: str, case_id: str, ccm: dict) -> None:
    """Called BEFORE a picture is saved. An edit of the saved picture carries its save
    time and stays in its round; a reading's draft has none, and starts the round of the
    fresh reading it came from."""
    at = since(team, client_id, case_id)
    if not ccm.get("_saved_at"):
        at = _fresh_reading(team, client_id, case_id) or at
    disk.write_json(_file(team, client_id, case_id), {"since": at})


def is_earlier(team: str, client_id: str, case_id: str, at: str) -> bool:
    """Whether something made at `at` belongs to a round that has ended."""
    start = since(team, client_id, case_id)
    return bool(start) and str(at or "") < start
