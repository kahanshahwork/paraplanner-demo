"""One list of the questions on a case, and the one place their answers live.

A MATTER has one number and its questions are parts a, b, c. The initial review, each
draft, each compliance report and the strategy check raise items; an item either joins a
matter already on the list or starts a new one. What is answered is kept here, against
the question, so a run made later sees it, a screen that shows the same matter shows the
same answer, and a returned Word file can only ever write to the question it was made for.

An item joins a matter when the run named it (`same_as: "Q12"`) or asks a question in
identical words. Telling that two differently worded questions are one matter is the
model's judgement, which is why every run is given the list with its numbers.

The stage records keep what each run found and are read with the list's answers laid over
them (`lay_*`). The list belongs to a round (services/rounds.py): a fresh reading starts
an empty one.

This module reads the stage files itself and imports their services only where needed, so
those services can use it.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Optional

from app.core.config import DEFAULT_FIRM
from app.services import answers_state, rounds, set_aside
from app.storage import disk, paths

_lock = threading.RLock()

ACKNOWLEDGED = "Acknowledged by you on the client picture"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _file(team, client_id, case_id):
    return paths.case_dir(DEFAULT_FIRM, team, client_id, case_id) / "questions.json"


def _load(team, client_id, case_id) -> dict:
    got = disk.read_json(_file(team, client_id, case_id), default=None)
    start = rounds.since(team, client_id, case_id)
    if not isinstance(got, dict):
        got = {"round": start, "next": 1, "matters": [], "earlier": []}
    elif got.get("round") != start:                  # a new round: the old list is kept, not used
        got = {"round": start, "next": 1, "matters": [],
               "earlier": [*got.get("earlier", []), {"round": got.get("round"), "matters": got.get("matters", [])}]}
    return got


def _case_dir(team, client_id, case_id):
    return paths.case_dir(DEFAULT_FIRM, team, client_id, case_id)


# ------------------------------------------------------- what each stage raised ---
def _ask(a: dict) -> dict:
    return {k: a[k] for k in ("ask", "answer", "options", "known", "practice") if a.get(k)}


def _own(parts, whole) -> dict:
    """The answer a stage record holds of its own, from before the list existed."""
    return {"parts": dict(parts or {}), "whole": "" if parts else str(whole or "").strip()}


def unasked(f: dict) -> bool:
    """A query an earlier build made by itself, which nobody answered. Only a model or a
    person raises a query, so it is no longer shown or counted."""
    return f.get("checked_by") == "app" and not (f.get("resolution") or f.get("parts"))


def review_items(review: Optional[dict]) -> list[dict]:
    out = []
    for coll in ("findings", "confirmations"):
        for f in (review or {}).get(coll, []) or []:
            if unasked(f):
                continue
            ident = f.get("finding_id") or f.get("confirmation_id")
            if coll == "confirmations":
                asks = [] if f.get("asked_in") or not f.get("asked_as") else [{"ask": f["asked_as"], "answer": "confirm"}]
            else:
                asks = f.get("asks") or ([] if f.get("asked_in") or not f.get("query")
                                         else [{"ask": f["query"], "answer": "fill"}])
            refs = f.get("refers_to") or {}
            found = [*(f.get("holds") or []), *(f.get("missing_items") or []), f.get("detail") or ""]
            out.append({"item": ident, "title": f.get("title") or f.get("asked_as") or f.get("query") or "Question",
                        "asks": asks, "same_as": f.get("same_as"),
                        "group": "needed" if f.get("severity") == "blocking" else "quick",
                        "detail": [("Found", "; ".join(str(x).strip().rstrip(".;") for x in found if str(x).strip())),
                                   ("Why it matters", f.get("why") or f.get("means"))],
                        "refs": [*(refs.get("parameters") or []), *(refs.get("observations") or [])],
                        "conflict": f.get("kind") == "conflict" or f.get("group") == "conflicts",
                        "settled": bool(f.get("answered_with")),
                        **_own(f.get("parts"), "" if f.get("answered_with") else f.get("resolution"))})
    return out


def draft_items(draft: dict) -> list[dict]:
    out = []
    for i in draft.get("issues", []):
        if i.get("kind") == "suggestion":
            continue
        fix = (draft.get("fixes") or {}).get(i["id"]) or {}
        if fix.get("state") in ("ready", "applied") and not (i.get("answer") or i.get("parts")):
            continue                                        # wording is ready: nothing to ask
        asks = [] if i.get("asked_in") else (fix.get("asks") or i.get("asks") or [])
        if not asks and not i.get("asked_in") and not i.get("same_as"):
            # The model put no question. The matter is listed as the model wrote it: its own
            # heading and words, with room to answer. The app writes no question.
            asks = [{"ask": fix.get("question") or i.get("title") or i.get("what"), "answer": "fill",
                     "known": [i["what"]] if i.get("what") and i.get("title") else []}]
        out.append({"item": i["id"], "title": i.get("title") or "", "asks": asks, "same_as": i.get("same_as"),
                    "group": "needed" if i.get("level") == "must" else "quick",
                    "detail": [("Found", i.get("what")), ("Why it matters", i.get("why") or fix.get("why")),
                               ("In the document", i.get("quote"))],
                    "refs": [], "conflict": False, "settled": bool(i.get("answered_with")),
                    **_own(i.get("parts"), "" if i.get("answered_with") else i.get("answer"))})
    return out


def compliance_rows(result: dict) -> list[tuple[str, dict, str, str]]:
    """(key, row, title, what was found) of every row of a report that can ask."""
    from app.services import compliance
    rows = [(e["entry_id"], e, e.get("title"), e.get("finding")) for e in result.get("ledger") or []
            if e.get("applies") and e.get("status") not in compliance.MET]
    rows += [(t["trace_id"], t, t.get("item"), t.get("source_needed")) for t in result.get("source_trace") or []
             if t.get("outcome") != "matched"]
    off = [x for x in result.get("cross_checks") or [] if x.get("agrees") is False]
    rows += [(f"sum-{n}", x, x.get("what"), x.get("working")) for n, x in enumerate(off)]
    return rows


def draft_key(review_id: str, row_key: str) -> str:
    """The mark a draft keeps a compliance answer under (ReportOnDocument.keyOf)."""
    return f"c{review_id[-6:]}-{row_key}"[:40]


def compliance_items(rec: dict, draft: Optional[dict], acked: set) -> list[dict]:
    out, rid = [], rec["review_id"]
    for key, row, title, found in compliance_rows(rec.get("result") or {}):
        # Already put elsewhere: it joins that matter and adds no question of its own.
        joins = bool(row.get("already_raised"))
        asks = row.get("asks") or []
        if key in acked or row.get("asked_in") or not (row.get("same_as") if joins else asks or row.get("same_as")):
            continue
        mine = (rec.get("answers") or {}).get(key) or {}
        parts, whole = mine.get("parts"), mine.get("text")
        if draft and not parts and not whole:
            parts = (draft.get("input_parts") or {}).get(draft_key(rid, key))
            whole = (draft.get("inputs") or {}).get(draft_key(rid, key))
        out.append({"item": key, "title": title or "", "asks": asks, "same_as": row.get("same_as"), "joins": joins,
                    # A minor finding does not hold the advice back.
                    "group": "quick" if row.get("severity") == "minor" else "needed",
                    "detail": [("Found", found)], "refs": [], "conflict": False, "settled": False,
                    **_own(parts, whole)})
    return out


def check_items(check: dict) -> list[dict]:
    return [{"item": q["id"], "title": f"{s['name']}: {q['what']}"[:300], "asks": [{"ask": q["what"], "answer": "fill"}],
             "same_as": None, "group": "needed", "detail": [("Why it matters", q.get("why"))], "refs": [],
             "conflict": False, "settled": False, **_own(None, q.get("answer"))}
            for s in check.get("strategies", []) for q in s.get("questions", [])]


# ------------------------------------------------------------------ the runs ---
def _json(path) -> Optional[dict]:
    got = disk.read_json(path, default=None)
    return got if isinstance(got, dict) else None


def _runs(team, client_id, case_id) -> list[dict]:
    """Every finished run of this round, oldest first: {stage, run, at, items}."""
    from app.services import run_history
    base, out = _case_dir(team, client_id, case_id), []
    fresh = lambda at: not rounds.is_earlier(team, client_id, case_id, at)          # noqa: E731
    reviews = {}
    folder = paths.runs_dir(DEFAULT_FIRM, team, client_id, case_id, "review")
    files = list(folder.glob("*.json")) if folder.exists() else []
    for path in [*files, paths.review_file(DEFAULT_FIRM, team, client_id, case_id)]:
        r = _json(path)
        if r and fresh(r.get("generated_at")):
            reviews[run_history.run_id_of(r, "review")] = r
    for rid, r in reviews.items():
        out.append({"stage": "review", "run": rid, "at": r.get("generated_at") or "", "items": review_items(r)})
    drafts = {}
    for did in disk.list_dirs(base / "drafts"):
        d = _json(base / "drafts" / did / "draft.json")
        if d and d.get("state") == "done" and fresh(d.get("created_at")):
            drafts[did] = d
            out.append({"stage": "draft", "run": did, "kind": d.get("kind"), "at": d.get("created_at") or "",
                        "items": draft_items(d)})
    acks = disk.read_json(base / "compliance" / "acknowledged.json", default=None) or []
    for rid in disk.list_dirs(base / "compliance"):
        rec = _json(base / "compliance" / rid / "review.json")
        if rec and rec.get("state") == "done" and rec.get("result") and fresh(rec.get("created_at")):
            acked = {a["entry_id"] for a in acks if a.get("review_id") == rid}
            made_from = drafts.get(rec.get("draft_id")) or {}
            out.append({"stage": "compliance", "run": rid, "at": rec.get("created_at") or "",
                        # The draft it checked has been changed since.
                        "stale": bool(made_from.get("compliance_stale")) and made_from.get("compliance_review_id") == rid,
                        "items": compliance_items(rec, drafts.get(rec.get("draft_id")), acked)})
    check = _json(base / "strategy_check.json")
    if check and check.get("strategies") and fresh(check.get("at")):
        out.append({"stage": "check", "run": "check", "at": check.get("at") or "", "items": check_items(check)})
    return sorted(out, key=lambda r: r["at"])


def _current(runs: list[dict]) -> set:
    """The newest finished run of each stage (drafts: of each kind of advice)."""
    newest = {}
    for r in runs:
        newest[(r["stage"], r.get("kind"))] = (r["stage"], r["run"])
    return set(newest.values())


# ------------------------------------------------------------------ the list ---
def _matter_of(book: dict, stage: str, run: str, item: str) -> tuple[Optional[dict], Optional[dict]]:
    for m in book["matters"]:
        for link in m["links"]:
            if (link["stage"], link["run"], link["item"]) == (stage, run, item):
                return m, link
    return None, None


def _find(book: dict, it: dict) -> Optional[dict]:
    named = str(it.get("same_as") or "").strip("[] ").lstrip("Qq")
    if named.isdigit():
        got = next((m for m in book["matters"] if m["number"] == int(named)), None)
        if got:
            return got
    words = {set_aside.key(a.get("ask")) for a in it["asks"]} - {""}
    return next((m for m in book["matters"] if words & {a["key"] for a in m["asks"]}), None)


def _join(book: dict, run: dict, it: dict) -> None:
    m = _find(book, it)
    if it.get("joins"):
        # Put elsewhere already: the screen shows that matter, and nothing new is asked.
        if m is not None:
            words = {set_aside.key(a.get("ask")) for a in it["asks"]}
            keys = [a["key"] for a in m["asks"] if a["key"] in words] or [a["key"] for a in m["asks"]]
            m["links"].append({"stage": run["stage"], "run": run["run"], "item": it["item"], "title": it["title"],
                               "asks": keys, "refs": it["refs"], "conflict": it["conflict"]})
        return
    if m is None:
        if not it["asks"]:
            return                                          # leans on another matter: nothing of its own
        m = {"number": book["next"], "title": it["title"], "group": it["group"], "detail": it["detail"],
             "asks": [], "links": [], "created_at": _now()}
        book["next"] += 1
        book["matters"].append(m)
    keys = []
    for i, a in enumerate(it["asks"]):
        k = set_aside.key(a.get("ask"))
        held = next((x for x in m["asks"] if x["key"] == k), None)
        if held is None:
            held = {"key": k, **_ask(a), "value": "", "whole": False, "by": "", "at": ""}
            m["asks"].append(held)
        keys.append(k)
        mine = str(it["parts"].get(str(i)) or it["whole"] or "").strip()
        if mine and not held["value"]:
            held.update(value=mine, whole=not it["parts"], at=run["at"])
    if it["group"] == "needed":
        m["group"] = "needed"
    m["links"].append({"stage": run["stage"], "run": run["run"], "item": it["item"], "title": it["title"],
                       "asks": keys, "refs": it["refs"], "conflict": it["conflict"]})


def acknowledged_ids(team, client_id, case_id) -> dict:
    """{id: words} of every value and observation acknowledged on the saved picture."""
    from app.storage.repositories import CCMRepo
    ccm = CCMRepo(team).get_current(client_id, case_id) or {}
    out = {}
    for area in ccm.get("areas") or []:
        for p in area.get("parameters") or []:
            if isinstance(p, dict) and p.get("acknowledged"):
                out[p.get("param_id")] = f"{area.get('label') or ''}: {p.get('label') or ''}".strip(": ")
    for o in ccm.get("observations") or []:
        if isinstance(o, dict) and o.get("acknowledged"):
            out[o.get("observation_id")] = str(o.get("text") or o.get("observation") or o.get("statement") or "")
    out.pop(None, None)
    return out


def _state(team, client_id, case_id, book: dict, current: set, stale: set) -> list[dict]:
    """Each matter with what is true of it now."""
    aside = {x["key"]: x for x in set_aside.read(team, client_id, case_id)}
    acked = acknowledged_ids(team, client_id, case_id)
    out = []
    for m in book["matters"]:
        held = next((aside[k] for k in (set_aside.key(x["title"]) for x in m["links"]) if k in aside), None)
        refs = {r for x in m["links"] for r in x.get("refs") or []}
        ack = (bool(refs) and refs <= set(acked) and not any(x.get("conflict") for x in m["links"])
               and not m.get("ack_off"))
        left = [a for a in m["asks"] if not a["value"]]
        out.append({**m,
                    "aside": held is not None or ack,
                    "reason": (held or {}).get("reason", "") if held else ACKNOWLEDGED if ack else "",
                    "left": left,
                    "earlier_text": bool(m["links"]) and all((x["stage"], x["run"]) in stale for x in m["links"]),
                    "current": any((x["stage"], x["run"]) in current for x in m["links"])})
    return out


def sync(team, client_id, case_id) -> tuple[dict, list[dict], set]:
    """Put on the list whatever a finished run has raised and is not yet there. Returns
    the list, its matters with their state, and the current runs."""
    with _lock:
        book = _load(team, client_id, case_id)
        runs = _runs(team, client_id, case_id)
        seen = {(x["stage"], x["run"], x["item"]) for m in book["matters"] for x in m["links"]}
        before = json.dumps(book, sort_keys=True)
        for run in runs:
            for it in run["items"]:
                if (run["stage"], run["run"], it["item"]) not in seen and not it["settled"]:
                    _join(book, run, it)
        if json.dumps(book, sort_keys=True) != before:
            disk.write_json(_file(team, client_id, case_id), book)
        current = _current(runs)
        stale = {(r["stage"], r["run"]) for r in runs if r.get("stale")}
        return book, _state(team, client_id, case_id, book, current, stale), current


def matters(team, client_id, case_id) -> list[dict]:
    return sync(team, client_id, case_id)[1]


def open_matters(team, client_id, case_id, *, stage: str = "", run: str = "") -> list[dict]:
    """What still waits: of one screen's run, or of the case's current runs."""
    out = []
    for m in matters(team, client_id, case_id):
        if m["aside"] or not m["left"]:
            continue
        if stage:
            keys = {k for x in m["links"] if x["stage"] == stage and (not run or x["run"] == run) for k in x["asks"]}
            left = [a for a in m["left"] if a["key"] in keys]
            if left:
                out.append({**m, "left": left})
        elif m["current"]:
            out.append(m)
    return out


def count(found: list[dict]) -> dict:
    """The one way questions are counted."""
    return {"matters": len(found), "questions": sum(len(m["left"]) for m in found),
            "needed": sum(1 for m in found if m["group"] == "needed")}


def letters(m: dict, a: dict) -> str:
    """12, or 12b where the matter has more than one question."""
    if len(m["asks"]) < 2:
        return str(m["number"])
    i = next(i for i, x in enumerate(m["asks"]) if x["key"] == a["key"])
    return f"{m['number']}{chr(ord('a') + i % 26)}"


# ------------------------------------------------------------------- answers ---
def write(team, client_id, case_id, stage: str, run: str, item: str, *, parts: Optional[dict] = None,
          whole: Optional[str] = None, by: str = "") -> None:
    """An answer given on a screen, kept against its question. `parts` answers some of an
    item's questions; `whole` answers all of them in the person's own words, and empty
    words take the answer back."""
    with _lock:
        sync(team, client_id, case_id)
        book = _load(team, client_id, case_id)
        m, link = _matter_of(book, stage, run, item)
        if m is None:
            return
        by_key = {a["key"]: a for a in m["asks"]}
        for i, k in enumerate(link["asks"]):
            if parts is not None and str(i) not in parts:
                continue
            said = str(parts[str(i)] if parts is not None else whole or "").strip()[:4000]
            by_key[k].update(value=said, whole=parts is None and bool(said), by=by, at=_now())
        disk.write_json(_file(team, client_id, case_id), book)


def write_question(team, client_id, case_id, number: int, key: str, answer: str, *, by: str) -> Optional[dict]:
    """An answer to one question by its place on the list (a returned Word file)."""
    with _lock:
        book = _load(team, client_id, case_id)
        m = next((m for m in book["matters"] if m["number"] == number), None)
        a = next((a for a in (m or {}).get("asks", []) if a["key"] == key), None)
        if a is None:
            return None
        a.update(value=answer.strip()[:4000], whole=False, by=by, at=_now())
        disk.write_json(_file(team, client_id, case_id), book)
        return a


def restore_acknowledged(team, client_id, case_id, stage: str, run: str, item: str) -> None:
    """The person wants an acknowledged matter asked after all."""
    with _lock:
        sync(team, client_id, case_id)
        book = _load(team, client_id, case_id)
        m, _link = _matter_of(book, stage, run, item)
        if m is not None:
            m["ack_off"] = True
            disk.write_json(_file(team, client_id, case_id), book)


# -------------------------------------------- laying the answers over a record ---
def _laid(found: list[dict], stage: str, run: str) -> dict:
    """{item: what the list says of it}."""
    out = {}
    for m in found:
        by_key = {a["key"]: a for a in m["asks"]}
        for x in m["links"]:
            if x["stage"] != stage or x["run"] != run:
                continue
            asks = [by_key[k] for k in x["asks"]]
            parts = {str(i): a["value"] for i, a in enumerate(asks) if a["value"]}
            whole = bool(asks) and all(a["whole"] for a in asks) and len({a["value"] for a in asks}) == 1
            if whole:
                text = asks[0]["value"]
            else:
                text = answers_state.compose([{"ask": a["ask"]} for a in asks], parts)
            out[x["item"]] = {"number": m["number"], "parts": None if whole else parts or None, "text": text,
                              "complete": bool(asks) and all(a["value"] for a in asks), "asks": len(asks),
                              "aside": m["aside"], "reason": m["reason"],
                              "labels": [letters(m, a) for a in asks]}
    return out


def _label(asks, labels: list) -> None:
    """Each question carries the same number and letter on every screen and in the file."""
    for a, said in zip(asks or [], labels):
        a["label"] = said


def lay_review(team, client_id, case_id, review: dict) -> dict:
    from app.services import run_history
    _book, found, _current_runs = sync(team, client_id, case_id)
    laid = _laid(found, "review", run_history.run_id_of(review, "review"))
    for coll in ("findings", "confirmations"):
        for f in review.get(coll, []) or []:
            got = laid.get(f.get("finding_id") or f.get("confirmation_id"))
            if not got:
                continue
            f["number"] = got["number"]
            _label(f.get("asks"), got["labels"])
            if not got["asks"]:
                continue
            for k in ("parts", "partial", "resolution", "answered_with"):
                f.pop(k, None)
            f["resolution"] = got["text"] or None
            if got["parts"]:
                f["parts"], f["partial"] = got["parts"], not got["complete"]
            if got["aside"]:
                f["status"], f["set_aside_reason"] = "dismissed", got["reason"]
            elif got["complete"]:
                f["status"] = "resolved"
            else:
                f["status"] = "open"
    answers_state.settle(review)
    from app.services.readiness import _recount
    _recount(review)
    review.setdefault("summary", {})["list"] = count(open_matters(team, client_id, case_id, stage="review",
                                                                  run=run_history.run_id_of(review, "review")))
    return review


def lay_draft(team, client_id, case_id, rec: dict) -> dict:
    _book, found, _current_runs = sync(team, client_id, case_id)
    laid = _laid(found, "draft", rec["draft_id"])
    for i in rec.get("issues", []):
        got = laid.get(i["id"])
        if not got:
            continue
        i["number"] = got["number"]
        _label(i.get("asks"), got["labels"])
        _label(((rec.get("fixes") or {}).get(i["id"]) or {}).get("asks"), got["labels"])
        if not got["asks"]:
            continue
        for k in ("parts", "partial", "answered_with"):
            i.pop(k, None)
        i["answer"] = got["text"]
        if got["parts"]:
            i["parts"], i["partial"] = got["parts"], not got["complete"]
        if got["aside"]:
            i["status"], i["set_aside_reason"] = "dismissed", got["reason"]
        elif i.get("status") != "settled":
            i["status"] = "answered" if got["complete"] else "open"
    from app.services.drafting import _settle_issues
    _settle_issues(rec)
    rec["list"] = count(open_matters(team, client_id, case_id, stage="draft", run=rec["draft_id"]))
    # A compliance report of this draft keeps its answers on the draft's page too.
    for r in {x["run"] for m in found for x in m["links"] if x["stage"] == "compliance"}:
        for item, got in _laid(found, "compliance", r).items():
            k = draft_key(r, item)
            if got["asks"]:
                rec.setdefault("inputs", {})[k] = got["text"]
                rec.setdefault("input_parts", {})[k] = got["parts"] or {}
    return rec


def lay_compliance(team, client_id, case_id, rec: dict) -> dict:
    _book, found, _current_runs = sync(team, client_id, case_id)
    held = rec.setdefault("answers", {})
    for item, got in _laid(found, "compliance", rec["review_id"]).items():
        if not got["asks"]:
            continue
        if got["text"]:
            held[item] = {**held.get(item, {}), "parts": got["parts"], "text": got["text"],
                          "complete": got["complete"]}
        else:
            held.pop(item, None)
    laid = _laid(found, "compliance", rec["review_id"])
    rec["numbers"] = {item: got["number"] for item, got in laid.items()}
    for key, row, _title, _found in compliance_rows(rec.get("result") or {}):
        if key in laid:
            _label(row.get("asks"), laid[key]["labels"])
    rec["list"] = count(open_matters(team, client_id, case_id, stage="compliance", run=rec["review_id"]))
    return rec


def lay_check(team, client_id, case_id, check: dict) -> dict:
    _book, found, _current_runs = sync(team, client_id, case_id)
    laid = _laid(found, "check", "check")
    for s in check.get("strategies", []):
        for q in s.get("questions", []):
            got = laid.get(q["id"])
            if got:
                q["number"], q["answer"] = got["number"], got["text"]
    return check


# -------------------------------------------------------- what a run is told ---
_RULE = ("Every question this case already has, by number. Assess the case or document as usual: this list never "
         "changes what is checked, a status or a severity. Where a matter you would raise is one of these, give its "
         "number (`same_as`, or `Same as:` in notes, or `already_raised` in a compliance report) and do not ask "
         "again for what it already asks. A matter marked ANSWERED is settled by those words, which are the "
         "adviser's statements and not client documents. A matter marked OPEN is not decided: do not choose an "
         "option, a figure or a side for it, and where the document depends on it say it is still to be confirmed. "
         "A matter marked SET ASIDE is not raised again unless the facts about it have changed.")


def _one(text) -> str:
    return " ".join(str(text or "").replace("===", "==").split())


def block(team, client_id, case_id) -> str:
    lines = []
    for m in matters(team, client_id, case_id):
        answered = [a for a in m["asks"] if a["value"]]
        if not (m["current"] or answered or m["aside"]):
            continue                                        # no longer raised by any current run
        lines.append(f"[Q{m['number']}] {_one(m['title'])}")
        if m["aside"]:
            lines.append("    SET ASIDE" + (f": {_one(m['reason'])}" if m["reason"] else ""))
            continue
        for a in m["asks"]:
            lines.append(f"    Asked: {_one(a['ask'])}")
            lines.append(f"      ANSWERED: {_one(a['value'])}" if a["value"] else "      OPEN")
    out = ["=== QUESTIONS ON THIS CASE ===\n" + _RULE + "\n" + "\n".join(lines)] if lines else []
    acked = acknowledged_ids(team, client_id, case_id)
    if acked:
        out.append("=== ACKNOWLEDGED BY THE ADVISER ===\n"
                   "The adviser has seen these on the client picture as they stand. Do not ask about them again. "
                   "Where one still matters to the advice, say so once as acknowledged, not as a question.\n"
                   + "\n".join(f"- {_one(k)}: {_one(v)}" for k, v in acked.items()))
    return "\n\n".join(out)


def answers_text(team, client_id, case_id) -> str:
    """Everything answered on the case, from whichever step it was asked."""
    return "\n".join(f"- Asked: {a['ask']}\n  Answered: {a['value']}"
                     for m in matters(team, client_id, case_id) if not m["aside"]
                     for a in m["asks"] if a["value"])


def unaside(team, client_id, case_id, stage: str, run: str, item: str) -> None:
    """A matter brought back comes back under every title it was raised with."""
    for m in matters(team, client_id, case_id):
        if any((x["stage"], x["run"], x["item"]) == (stage, run, item) for x in m["links"]):
            for x in m["links"]:
                set_aside.remove(team, client_id, case_id, x["title"])
            if m["reason"] == ACKNOWLEDGED:
                restore_acknowledged(team, client_id, case_id, stage, run, item)


def reword(team, client_id, case_id, stage: str, run: str, item: str, words: str) -> None:
    """The person's own wording of a query becomes the question of its matter."""
    with _lock:
        sync(team, client_id, case_id)
        book = _load(team, client_id, case_id)
        m, link = _matter_of(book, stage, run, item)
        k = set_aside.key(words)
        if m is None or not k:
            return
        old = [a for a in m["asks"] if a["key"] in link["asks"]]
        at = m["asks"].index(old[0]) if old else len(m["asks"])
        new = {"key": k, "ask": words.strip(), "answer": "fill", "value": "", "whole": False, "by": "", "at": ""}
        m["asks"] = [a for a in m["asks"] if a not in old]
        m["asks"].insert(at, new)
        for x in m["links"]:
            if set(x["asks"]) & {a["key"] for a in old}:
                x["asks"] = [k]
        disk.write_json(_file(team, client_id, case_id), book)


def compliance_link(team, client_id, case_id, key: str) -> Optional[tuple[str, str]]:
    """(report, row) of the mark a draft keeps a compliance answer under."""
    for m in matters(team, client_id, case_id):
        for x in m["links"]:
            if x["stage"] == "compliance" and draft_key(x["run"], x["item"]) == key:
                return x["run"], x["item"]
    return None
