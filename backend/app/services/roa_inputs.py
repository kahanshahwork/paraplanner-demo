"""
What a record of advice stands on, kept with the case: the earlier advice documents,
and what the adviser has confirmed about the client since.

These are kept apart from the case's documents on purpose. The documents build the
picture of the client as they are NOW; an earlier Statement of Advice describes them as
they were THEN. Reading both into one picture would turn every change into a conflict.
So the earlier advice goes to the writer whole, as its own dated text.

Only the words are kept (services/doc_text). A page with no text is counted and said.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

from app.core.config import DEFAULT_FIRM
from app.services import doc_text, roa_case
from app.storage import disk, paths

KINDS = {"soa": "Statement of Advice", "roa": "Record of Advice"}
MAX_DOCUMENTS = 12
MAX_CHANGES = 8000
MAX_ENTERED = 12000


class Refused(ValueError):
    """The message is shown to the person, so it says what to do."""


class NotReady(ValueError):
    """A record of advice cannot be drafted yet; the message says what is missing."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dir(team: str, client_id: str, case_id: str, firm: str = DEFAULT_FIRM) -> Path:
    return paths.case_dir(firm, team, client_id, case_id) / "roa"


def load(team: str, client_id: str, case_id: str, *, sync: bool = True) -> dict:
    if sync:
        roa_case.sync_earlier(team, client_id, case_id)
    rec = disk.read_json(_dir(team, client_id, case_id) / "record.json", default=None) or {}
    out = {"documents": rec.get("documents") or [], "check": rec.get("check")}
    if rec.get("removed"):
        out["removed"] = rec["removed"]
    return out


def _save(team: str, client_id: str, case_id: str, rec: dict) -> dict:
    disk.write_json(_dir(team, client_id, case_id) / "record.json", rec)
    return rec


def text_of(team: str, client_id: str, case_id: str, doc_id: str) -> str:
    return (_dir(team, client_id, case_id) / "docs" / f"{doc_id}.txt").read_text(encoding="utf-8")


def bring_in(team: str, client_id: str, case_id: str, wanted: list) -> None:
    """Earlier advice copied from the case this one was made from: (id, entry, text)."""
    rec = disk.read_json(_dir(team, client_id, case_id) / "record.json", default=None) or {}
    documents, seen = rec.get("documents") or [], set(rec.get("removed") or [])
    seen |= {d["doc_id"] for d in documents}
    added = False
    for doc_id, entry, text in wanted:
        if doc_id in seen:
            continue
        seen.add(doc_id)
        body = text()
        folder = _dir(team, client_id, case_id) / "docs"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{doc_id}.txt").write_text(body, encoding="utf-8")
        documents.append({**entry, "chars": len(body)})
        added = True
    if added:
        rec["documents"] = sorted(documents, key=lambda d: d["dated"])
        disk.write_json(_dir(team, client_id, case_id) / "record.json", rec)


def _day(value: str, what: str) -> str:
    try:
        d = date.fromisoformat((value or "").strip())
    except ValueError:
        raise Refused(f"Give the date {what}.") from None
    if d > date.today():
        raise Refused(f"The date {what} cannot be in the future.")
    return d.isoformat()


def add_document(team: str, client_id: str, case_id: str, *, path: Path, name: str,
                 kind: str, dated: str, by: str) -> dict:
    if kind not in KINDS:
        raise Refused("Say whether this is a Statement of Advice or a Record of Advice.")
    rec = load(team, client_id, case_id)
    if len(rec["documents"]) >= MAX_DOCUMENTS:
        raise Refused(f"Add at most {MAX_DOCUMENTS} earlier advice documents.")
    day = _day(dated, "on the document")
    try:
        got = doc_text.read(path)
    except doc_text.Unreadable as exc:
        raise Refused(str(exc)) from exc
    unread = got.get("scanned") or []
    if got.get("pages") and len(unread) >= got["pages"]:
        raise Refused("This document is a scan with no text in it. Add the Word copy, or a PDF saved from Word.")
    doc_id = f"doc_{uuid.uuid4().hex[:8]}"
    folder = _dir(team, client_id, case_id) / "docs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{doc_id}.txt").write_text(got["text"], encoding="utf-8")
    rec["documents"].append({"doc_id": doc_id, "name": name, "kind": kind, "dated": day,
                             "chars": len(got["text"]), "unread_pages": unread,
                             "added_at": _now(), "by": by})
    rec["documents"].sort(key=lambda d: d["dated"])
    return _save(team, client_id, case_id, rec)


def add_by_hand(team: str, client_id: str, case_id: str, *, dated: str, given_by: str,
                circumstances: str, recommended: str, why: str, source: str,
                own_soa: bool, by: str) -> dict:
    """The earlier Statement of Advice when no copy can be read: its particulars, typed in,
    with where they were checked. It is marked as typed, so nothing reads it as the document."""
    if not own_soa:
        raise Refused("A record of advice can only rest on a Statement of Advice this practice gave, "
                      "that set out the client's circumstances. Without one, draft a Statement of Advice.")
    fields = {"Who gave it": given_by, "The client's circumstances it set out": circumstances,
              "What was recommended": recommended, "Why it was recommended": why,
              "Where these details were checked": source}
    fields = {k: (v or "").strip() for k, v in fields.items()}
    if not all(fields.values()):
        raise Refused("Fill in every box: a record of advice needs the earlier circumstances, advice and reasons.")
    text = "\n\n".join(f"{k}:\n{v}" for k, v in fields.items())
    if len(text) > MAX_ENTERED:
        raise Refused("That is too long. Keep to brief particulars.")
    rec = load(team, client_id, case_id)
    if len(rec["documents"]) >= MAX_DOCUMENTS:
        raise Refused(f"Add at most {MAX_DOCUMENTS} earlier advice documents.")
    day = _day(dated, "of the earlier advice")
    doc_id = f"doc_{uuid.uuid4().hex[:8]}"
    folder = _dir(team, client_id, case_id) / "docs"
    folder.mkdir(parents=True, exist_ok=True)
    head = "TYPED IN BY HAND. These are brief particulars entered from the source named below, not the document itself."
    (folder / f"{doc_id}.txt").write_text(f"{head}\n\n{text}", encoding="utf-8")
    rec["documents"].append({"doc_id": doc_id, "name": "Details typed in by hand", "kind": "soa", "dated": day,
                             "chars": len(text), "unread_pages": [], "entered": True,
                             "added_at": _now(), "by": by})
    rec["documents"].sort(key=lambda d: d["dated"])
    return _save(team, client_id, case_id, rec)


def remove_document(team: str, client_id: str, case_id: str, doc_id: str) -> dict:
    rec = load(team, client_id, case_id)
    keep = [d for d in rec["documents"] if d["doc_id"] != doc_id]
    if len(keep) == len(rec["documents"]):
        raise Refused("That document is no longer on this case.")
    (_dir(team, client_id, case_id) / "docs" / f"{doc_id}.txt").unlink(missing_ok=True)
    rec["documents"] = keep
    rec["removed"] = [*rec.get("removed", []), doc_id]   # one brought across is not brought back
    return _save(team, client_id, case_id, rec)


STATUSES = ("unchanged", "changed", "not_confirmed")


def set_check(team: str, client_id: str, case_id: str, *, status: str, checked_on: str,
              how: str, changes: str, by: str) -> dict:
    """What the adviser has confirmed. "not_confirmed" is a real answer: the draft is
    written with it as a question back to the adviser, and never as though confirmed."""
    how, changes = (how or "").strip(), (changes or "").strip()
    if status not in STATUSES:
        raise Refused("Say what the adviser has confirmed.")
    day = ""
    if status != "not_confirmed":
        day = _day(checked_on, "the adviser checked with the client")
        if not how:
            raise Refused("Say how the adviser confirmed it.")
    if status == "changed" and not changes:
        raise Refused("Describe what has changed.")
    if status == "unchanged" and changes:
        raise Refused("Either nothing has changed, or describe what has. Not both.")
    if len(changes) > MAX_CHANGES or len(how) > 300:
        raise Refused("That is too long. Keep to what changed.")
    rec = load(team, client_id, case_id)
    rec["check"] = {"status": status, "checked_on": day, "how": how, "changes": changes,
                    "by": by, "recorded_at": _now()}
    return _save(team, client_id, case_id, rec)


def earlier_block(team: str, client_id: str, case_id: str) -> str:
    """The earlier advice alone, for the initial review, which runs before the adviser has
    confirmed anything."""
    documents = load(team, client_id, case_id)["documents"]
    if not documents:
        return ""
    out = ["===== EARLIER ADVICE =====",
           "Advice given to this client before, as text. It is not the client's current position."]
    for d in documents:
        out.append(f"----- {KINDS[d['kind']]} dated {d['dated']} | {d['name']} -----")
        out.append(text_of(team, client_id, case_id, d["doc_id"]).rstrip())
        out.append(f"----- END {d['name']} -----")
    out.append("===== END EARLIER ADVICE =====")
    return "\n".join(out)


def prompt_block(team: str, client_id: str, case_id: str) -> str:
    """The earlier advice and the adviser's record, as the writer receives them, after
    the client picture. Deterministic, so a chat's prompt prefix stays the same."""
    rec = load(team, client_id, case_id)
    if not rec["documents"]:
        raise NotReady("Add the client's earlier Statement of Advice before drafting a record of advice.")
    check = rec["check"]
    if not check:
        raise NotReady("Record what the adviser has confirmed since that advice before drafting a record of advice.")
    out = ["===== EARLIER ADVICE =====",
           "Advice given to this client before, as text. It says what was known and advised on "
           "its own date. It is not the client's current position."]
    folder = _dir(team, client_id, case_id) / "docs"
    for d in rec["documents"]:
        unread = d.get("unread_pages") or []
        note = f" | {len(unread)} page(s) could not be read" if unread else ""
        out.append(f"----- {KINDS[d['kind']]} dated {d['dated']} | {d['name']}{note} -----")
        out.append((folder / f"{d['doc_id']}.txt").read_text(encoding="utf-8").rstrip())
        out.append(f"----- END {d['name']} -----")
    out.append("===== END EARLIER ADVICE =====")
    out.append("")
    out.append("===== ADVISER'S RECORD OF WHAT WAS CHECKED WITH THE CLIENT =====")
    if check["status"] == "not_confirmed":
        out.append("The adviser has NOT yet confirmed whether anything has changed since the earlier advice.")
        if check["changes"]:
            out.append("Noted so far, unconfirmed:\n" + check["changes"])
    else:
        out.append(f"Checked on: {check['checked_on']}")
        out.append(f"How: {check['how']}")
        out.append("The adviser records that nothing significant has changed." if check["status"] == "unchanged"
                   else "The adviser records these changes:\n" + check["changes"])
    out.append("===== END RECORD =====")
    return "\n".join(out)
