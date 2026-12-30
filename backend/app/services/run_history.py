"""
Run history: how many times a case was extracted or reviewed, and when.

THE PROBLEM THIS SOLVES. extraction.json and review.json are single files. A
re-run replaced the file, so only the newest run survived and nobody could say
that the same case had been extracted three times, on which days, or which one
the verified picture came from.

THE RULE. The file a screen reads (extraction.json, review.json) stays exactly as
it was and always holds the LATEST run, so nothing that reads it changes. What is
new is that when a run is about to replace it, the file it replaces is moved,
whole, into runs/<kind>/<run_id>.json first. The list is therefore the archived
runs plus the one in the main file. Nothing is copied twice and nothing is
re-derived: an archived run is the record exactly as it was on the day it was
replaced, including any answers the adviser had recorded against its findings.

A case that was run before this existed has its one record in the main file and
shows as one run, dated from the record's own timestamp. No migration is needed.
"""
from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timezone
from typing import Optional

from app.core.config import DEFAULT_FIRM
from app.storage import disk, paths

KINDS = ("extraction", "review")
_SAFE = re.compile(r"^[A-Za-z0-9_\-]{3,80}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_run_id(kind: str) -> str:
    prefix = "ext" if kind == "extraction" else "rev"
    return f"{prefix}_{time.strftime('%Y%m%d%H%M%S', time.gmtime())}_{uuid.uuid4().hex[:4]}"


def _main_path(kind, team, client_id, case_id, firm=DEFAULT_FIRM):
    return (paths.case_extraction if kind == "extraction" else paths.review_file)(
        firm, team, client_id, case_id)


def _stamp_of(rec: dict, kind: str) -> str:
    return (rec.get("saved_at") if kind == "extraction" else rec.get("generated_at")) or ""


def run_id_of(rec: dict, kind: str) -> str:
    """The id a record answers to. Extraction records carry run_id; reviews have
    always carried review_id. A record from before either existed gets an id
    derived from its own timestamp so it is stable between calls."""
    rid = rec.get("run_id") or (rec.get("review_id") if kind == "review" else None)
    if rid:
        return str(rid)
    stamp = re.sub(r"[^0-9]", "", _stamp_of(rec, kind))[:14] or "00000000000000"
    return f"{'ext' if kind == 'extraction' else 'rev'}_{stamp}_old"


def archive_current(kind: str, team: str, client_id: str, case_id: str,
                    firm: str = DEFAULT_FIRM) -> Optional[str]:
    """Move the record about to be replaced into history. Returns its run id, or
    None when there was nothing to keep. Called BEFORE the new record is written,
    so a crash between the two leaves the old run in both places rather than in
    neither."""
    main = _main_path(kind, team, client_id, case_id, firm)
    rec = disk.read_json(main, default=None)
    if not isinstance(rec, dict):
        return None
    rid = run_id_of(rec, kind)
    rec = dict(rec)
    rec.setdefault("run_id", rid)
    disk.write_json(paths.run_file(firm, team, client_id, case_id, kind, rid), rec)
    return rid


def _summary(rec: dict, kind: str) -> dict:
    rid = run_id_of(rec, kind)
    if kind == "extraction":
        ccm = rec.get("draft_ccm") if isinstance(rec.get("draft_ccm"), dict) else None
        areas = (ccm or {}).get("areas") or []
        report = rec.get("merge_report") or {}
        return {
            "run_id": rid,
            "at": _stamp_of(rec, kind),
            "ok": bool(rec.get("ok")),
            "error": rec.get("error"),
            "mode": rec.get("mode") or "fresh",
            "files_read": list(rec.get("files_read") or []),
            "read_ids": list(rec.get("read_ids") or []),
            "parameters": sum(len(a.get("parameters") or []) for a in areas if isinstance(a, dict)),
            "areas": len(areas),
            "tokens_in": rec.get("tokens_in", 0),
            "tokens_out": rec.get("tokens_out", 0),
            "res_version": rec.get("res_version"),
            "added": (report.get("counts") or {}).get("added_parameters") if report else None,
            # The adviser's own note sent with this run, if any. Each run keeps
            # its own — a second run with a different note does not change the
            # first one's.
            "instruction": rec.get("instruction") or None,
        }
    counts = ((rec.get("summary") or {}).get("counts")) or {}
    findings = rec.get("findings") or []
    return {
        "run_id": rid,
        "at": _stamp_of(rec, kind),
        "ok": True,
        "ccm_version": rec.get("ccm_version"),
        "ccm_source": rec.get("ccm_source"),
        "findings": len(findings),
        "answered": sum(1 for f in findings if f.get("status") in ("resolved", "answered")),
        "dismissed": sum(1 for f in findings if f.get("status") == "dismissed"),
        "open": sum(1 for f in findings if f.get("status") == "open"),
        "counts": counts,
        "res_version": rec.get("res_version"),
        "tokens_in": rec.get("tokens_in", 0),
        "tokens_out": rec.get("tokens_out", 0),
        "instruction": rec.get("instruction") or None,
    }


def list_runs(kind: str, team: str, client_id: str, case_id: str,
              firm: str = DEFAULT_FIRM) -> list[dict]:
    """Newest first. `current` marks the newest run that finished — the one the
    screens show. A run that did not finish is listed (it cost something and the
    adviser should be able to see it happened) but is never marked current."""
    recs: dict[str, dict] = {}
    d = paths.runs_dir(firm, team, client_id, case_id, kind)
    if d.exists():
        for f in d.glob("*.json"):
            rec = disk.read_json(f, default=None)
            if isinstance(rec, dict):
                recs[run_id_of(rec, kind)] = rec
    main = disk.read_json(_main_path(kind, team, client_id, case_id, firm), default=None)
    if isinstance(main, dict):
        recs[run_id_of(main, kind)] = main          # the main file wins on a clash
    out = [_summary(r, kind) for r in recs.values()]
    out.sort(key=lambda r: r["at"] or "", reverse=True)
    if kind == "review":
        from app.services import rounds          # here: rounds reads the extraction history
        for r in out:
            r["earlier_round"] = rounds.is_earlier(team, client_id, case_id, r["at"])
    for r in out:
        r["current"] = False
    for r in out:
        if r.get("ok") and not r.get("earlier_round"):
            r["current"] = True
            break
    return out


def get_run(kind: str, team: str, client_id: str, case_id: str, run_id: str,
            firm: str = DEFAULT_FIRM) -> Optional[dict]:
    if not _SAFE.match(run_id or ""):
        return None                                   # an id is never a path
    main = disk.read_json(_main_path(kind, team, client_id, case_id, firm), default=None)
    if isinstance(main, dict) and run_id_of(main, kind) == run_id:
        return main
    rec = disk.read_json(paths.run_file(firm, team, client_id, case_id, kind, run_id), default=None)
    return rec if isinstance(rec, dict) else None


def latest_good_extraction(team: str, client_id: str, case_id: str,
                           firm: str = DEFAULT_FIRM) -> Optional[dict]:
    """The newest extraction that produced a picture, whether or not a later
    attempt failed. A failed run replaces extraction.json (it always did), so
    without this a failure would hide the draft a good run had made."""
    for s in list_runs("extraction", team, client_id, case_id, firm):
        if s["ok"]:
            rec = get_run("extraction", team, client_id, case_id, s["run_id"], firm)
            if rec and isinstance(rec.get("draft_ccm"), dict):
                return rec
    return None
