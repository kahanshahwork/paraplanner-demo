"""Sending a case's questions and documents to an adviser ("ParaIQ Advisor").

Nothing goes by itself unless its switch is on for the case. A person presses Send on the
questions they want answered or the documents they want seen; the only automatic send is
each newly approved CCM, and that switch starts off. What is sent is locked by the sharing
program (`paraiq-share`, from the paraiq-advisor repository) and waits in storage only until
the adviser app collects it. What comes back is an answer to a question that was sent, which
goes on the case's one question list, or a file the adviser dropped, which waits under the
case until someone adds it to the documents.

The private keys never pass through this module: they stay in the sharing program's own
folder, locked to the Windows account.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.core import security
from app.core.config import DEFAULT_FIRM
from app.services import question_list
from app.storage import disk, paths, vault
from app.storage.repositories import CCMRepo, CaseRepo, ClientRepo

log = logging.getLogger("adviser_share")
MAX_BYTES = 100 * 1024 * 1024
_lock = threading.RLock()


class ShareError(RuntimeError):
    pass


def helper() -> Path | None:
    exe = "paraiq-share.exe" if os.name == "nt" else "paraiq-share"
    named = os.environ.get("PARAIQ_SHARE_HELPER")
    repo = Path(__file__).resolve().parents[3]
    # The ready-made program ships in the paraiq-advisor folder, kept beside this one.
    for p in ([Path(named)] if named else [repo / "backend" / "bin" / exe, repo.parent / "paraiq-advisor" / "bin" / exe]):
        if p.is_file():
            return p
    return None


def _home(team: str) -> Path:
    return paths.team_dir(DEFAULT_FIRM, team) / "adviser_share"


def _node(team: str) -> Path:
    """The sharing program's own folder. It works with real files, so once file names are
    hidden it sits apart, holding only random names."""
    return vault.sharing_dir(team) or _home(team) / "node"


def _with_key(args: dict | None) -> dict:
    """The sharing program locks what it keeps with the same key. Passed on stdin only."""
    key = vault.key()
    return {**(args or {}), **({"data_key": key.hex()} if key else {})}


def run(team: str, cmd: str, args: dict | None = None) -> dict:
    exe = helper()
    if not exe:
        raise ShareError("The sharing program isn't installed yet (backend\\bin\\paraiq-share.exe).")
    with _lock:
        try:
            done = subprocess.run([str(exe), str(_node(team)), cmd],
                                  input=json.dumps(_with_key(args)), capture_output=True, text=True,
                                  encoding="utf-8", timeout=300,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out = json.loads(done.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            raise ShareError("The sharing program didn't answer.") from e
    if not out.get("ok"):
        raise ShareError(out.get("error") or "Sharing failed.")
    return out["result"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------- per case record ---
def _case_file(team, client_id, case_id) -> Path:
    return paths.case_dir(DEFAULT_FIRM, team, client_id, case_id) / "adviser_share.json"


def record(team, client_id, case_id) -> dict:
    got = disk.read_json(_case_file(team, client_id, case_id), default=None) or {}
    base = {"enabled": False, "peer": "", "queries": [], "documents": [], "progress": False,
            "auto_ccm": False, "ccm_sent": 0, "last": {}, "sent": {}, "drafts": [], "draft_hash": {},
            "activity": [], "received": []}
    return {**base, **got}


def _save(team, client_id, case_id, rec: dict) -> None:
    rec["activity"] = rec["activity"][-100:]
    disk.write_json(_case_file(team, client_id, case_id), rec)


def _index(team) -> dict:
    return disk.read_json(_home(team) / "cases.json", default={}) or {}


def _note(rec: dict, text: str) -> None:
    rec["activity"].append({"at": _now(), "text": text})


# ------------------------------------------------------------- what can be shared ---
def _current_runs(team, client_id, case_id) -> dict:
    """(stage, run) to the picker's group: the current initial review, and each written draft."""
    from app.services import readiness, run_history
    out = {("draft", d["draft_id"]): d["draft_id"] for d in drafts(team, client_id, case_id)}
    review = readiness.get_review(client_id, case_id, team=team)
    if review:
        out[("review", run_history.run_id_of(review, "review"))] = "review"
    return out


def drafts(team, client_id, case_id) -> list[dict]:
    """The written SoAs and RoAs of the case, newest first."""
    from app.services import drafting
    return [{"draft_id": d["draft_id"], "kind": d["kind"], "at": d["at"]}
            for d in drafting.list_drafts(team, client_id, case_id) if d["state"] == "done"]


def queries(team, client_id, case_id, only: str | None = None) -> list[dict]:
    """Every question on the case's one list that isn't set aside. With `only` (the same
    screen names as the Word file: "", "review", "draft:<id>"), just what is still open there."""
    if only is None:
        found = [(m, m["asks"]) for m in question_list.matters(team, client_id, case_id)
                 if not m["aside"] and m["current"]]
    else:
        from app.services import question_file
        stage, run = question_file._screen(team, client_id, case_id, only)
        found = [(m, m["left"]) for m in question_list.open_matters(team, client_id, case_id, stage=stage, run=run)]
    now = _current_runs(team, client_id, case_id)
    out = []
    for m, asks in found:
        for a in asks:
            out.append({"from": sorted({now[(x["stage"], x["run"])] for x in m.get("links", [])
                                        if a["key"] in x.get("asks", []) and (x["stage"], x["run"]) in now}),
                        "id": f"{m['number']}:{a['key']}", "number": question_list.letters(m, a), "matter": m["number"],
                        "known": a.get("known") or [], "practice": bool(a.get("practice")),
                        "title": m["title"], "ask": a.get("ask", ""), "kind": a.get("answer", ""),
                        "options": a.get("options") or [], "answer": a.get("value") or ""})
    return out


def _uploads(team, client_id, case_id) -> Path:
    return paths.case_uploads(DEFAULT_FIRM, team, client_id, case_id)


def documents(team, client_id, case_id) -> list[dict]:
    up = _uploads(team, client_id, case_id)
    if not up.exists():
        return []
    return [{"name": p.name, "size": p.stat().st_size, "too_large": p.stat().st_size > MAX_BYTES}
            for p in sorted(up.iterdir(), key=lambda p: p.name) if p.is_file() and p.suffix != ".part"]


def _doc_id(name: str) -> str:
    return "d-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:24]


def _progress(team, client_id, case) -> list[dict]:
    from app.services import readiness
    status = case.status
    return [
        {"title": "Documents read", "done": status != "created" and status != "extracting"},
        {"title": "Initial review", "done": readiness.get_review(client_id, case.case_id, team=team) is not None},
        {"title": "Client picture verified", "done": case.ccm_version > 0},
        {"title": "Advice drafted", "done": status == "soa_generated"},
    ]


CCM_DOC, CCM_NAME = "d-ccm", "Client information (CCM).json"
CCM_FORMAT = 2                                  # 1 was a Word file; 2 is the record itself, shown as it is here


def _sent_queries(team, client_id, case_id, rec: dict) -> list[dict]:
    """The questions this adviser has, as they read now. One that has since left the current
    runs is still theirs; one set aside is taken back."""
    wanted = set(rec["queries"])
    now = {}
    for m in question_list.matters(team, client_id, case_id):
        for a in m["asks"]:
            qid = f"{m['number']}:{a['key']}"
            if qid in wanted:
                now[qid] = None if m["aside"] else {
                    "id": qid, "number": question_list.letters(m, a), "matter": m["number"], "title": m["title"],
                    "ask": a.get("ask", ""), "kind": a.get("answer", ""), "options": a.get("options") or [],
                    "known": a.get("known") or [], "practice": bool(a.get("practice")), "answer": a.get("value") or ""}
    before = {q["id"]: q for q in rec["last"].get("queries", [])}
    return [q for qid in rec["queries"] if (q := now.get(qid, before.get(qid)))]


def _sent_review(team, client_id, case_id, sent: set) -> dict | None:
    """The initial review's matters that hold a sent question, as its own page shows them,
    cut down to the questions sent. `qids` names each question in the order it is asked."""
    from app.services import readiness, run_history
    review = readiness.get_review(client_id, case_id, team=team)
    if not review:
        return None
    run = run_history.run_id_of(review, "review")
    ids = {}
    for m in question_list.matters(team, client_id, case_id):
        for link in m["links"]:
            if link["stage"] == "review" and link["run"] == run:
                ids[link["item"]] = [f"{m['number']}:{k}" for k in link["asks"]]

    def mine(rows, key):
        out = []
        for row in rows or []:
            qids = ids.get(row.get(key)) or []
            keep = [i for i, q in enumerate(qids) if q in sent]
            if not keep:
                continue
            row = {k: v for k, v in row.items() if k not in ("parts", "resolution", "partial", "answered_with")}
            asks = row.get("asks") or []
            if asks:
                row["asks"] = [asks[i] for i in keep if i < len(asks)]
            out.append({**row, "qids": [qids[i] for i in keep]})
        return out

    found = {"review_id": review.get("review_id") or run, "ccm_source": review.get("ccm_source"),
             "findings": mine(review.get("findings"), "finding_id"),
             "confirmations": mine(review.get("confirmations"), "confirmation_id")}
    return found if found["findings"] or found["confirmations"] else None



DRAFT_NAMES = {"soa": "Statement of Advice", "roa": "Record of Advice"}


def _draft_doc(draft_id: str) -> str:
    return "d-adv-" + hashlib.sha256(draft_id.encode("utf-8")).hexdigest()[:24]


def _draft_file(draft: dict, name: str) -> str:
    return f"{DRAFT_NAMES.get(draft['kind'], 'Advice')} {draft['created_at'][:10]}.json"


def _sent_draft(team, client_id, case_id, draft_id: str, sent: set) -> dict | None:
    from app.services import drafting
    draft = drafting.get(team, client_id, case_id, draft_id)
    if not draft or draft.get("state") != "done" or not draft.get("document"):
        return None
    asked = {}
    for m in question_list.matters(team, client_id, case_id):
        for link in m["links"]:
            if link["stage"] == "draft" and link["run"] == draft_id:
                asked[link["item"]] = [f"{m['number']}:{k}" for k in link["asks"]]
    matters = []
    for i in draft.get("issues", []):
        qids = [q for q in asked.get(i["id"], []) if q in sent]
        if qids:
            matters.append({**{k: i.get(k) for k in ("id", "number", "kind", "level", "title", "what", "why", "quote", "heading")},
                            "qids": qids})
    return {"draft_id": draft_id, "kind": draft["kind"], "created_at": draft["created_at"],
            "document": draft["document"], "issues": matters}


def _draft_docs(team, client_id, case_id, rec: dict, sent: set) -> list[dict]:
    """Each sent draft as it reads now: {doc, name, body}."""
    out = []
    for did in rec["drafts"]:
        found = _sent_draft(team, client_id, case_id, did, sent)
        if found:
            out.append({"doc": _draft_doc(did), "name": _draft_file(found, DRAFT_NAMES.get(found["kind"], "")),
                        "body": json.dumps(found, sort_keys=True)})
    return out


def snapshot(team, client_id, case_id, rec: dict) -> dict:
    """Exactly what the adviser holds after this send. Nothing unsent is in it."""
    case = CaseRepo(team).get(client_id, case_id)
    client = ClientRepo(team).get(client_id)
    have = {d["name"] for d in documents(team, client_id, case_id) if not d["too_large"]}
    listed = [{"doc": _doc_id(n), "name": n} for n in rec["documents"] if n in have]
    if rec["ccm_sent"]:
        listed.append({"doc": CCM_DOC, "name": CCM_NAME})
    sent = _sent_queries(team, client_id, case_id, rec)
    listed += [{"doc": d["doc"], "name": d["name"]}
               for d in _draft_docs(team, client_id, case_id, rec, {q["id"] for q in sent})]
    return {
        "id": case_id,
        "title": case.name,
        "client": client.display_name if client else "",
        "progress": _progress(team, client_id, case) if rec["progress"] else [],
        "queries": sent,
        "review": _sent_review(team, client_id, case_id, {q["id"] for q in sent}),
        "documents": listed,
    }


def _connect(team, client_id, case_id, rec: dict, peer: str, by: str) -> None:
    """Point the case at an adviser. Changing adviser takes it back from the first."""
    state = run(team, "view")["view"]
    _drop_gone(rec, state["peers"])
    peer = peer or rec["peer"]
    who = next((p for p in state["peers"] if p["id"] == peer and p["status"] == "paired"), None)
    if not who:
        raise ShareError("Choose an adviser whose code you have checked.")
    if rec["enabled"] and rec["peer"] != peer:
        _stop(team, case_id, rec, by)
    if not rec["enabled"]:
        rec.update(enabled=True, peer=peer)
        _note(rec, f"{by} connected {who['name']} to this case")
    index = _index(team)
    index[case_id] = client_id
    disk.write_json(_home(team) / "cases.json", index)


def _forget(rec: dict) -> None:
    """The case is no longer connected to anyone. What came from them stays."""
    rec.update(enabled=False, peer="", queries=[], documents=[], progress=False,
               auto_ccm=False, ccm_sent=0, last={}, sent={}, drafts=[], draft_hash={})


def _drop_gone(rec: dict, peers: list) -> bool:
    """A case still pointing at an adviser who has since been removed is let go."""
    if not rec["peer"] or any(p["id"] == rec["peer"] for p in peers):
        return False
    _forget(rec)
    _note(rec, "The adviser this case was connected to has been removed")
    return True


def _stop(team, case_id, rec: dict, by: str) -> None:
    try:
        run(team, "unshare", {"peer": rec["peer"], "case": case_id})
    except ShareError as e:
        log.warning("could not tell the adviser app: %s", e)
    _forget(rec)
    _note(rec, f"{by} stopped sharing")


def send(team, client_id, case_id, *, peer: str = "", queries_: list[str] = (), documents_: list[str] = (),
         drafts_: list[str] = (), ccm: bool = False, progress: bool | None = None, by: str) -> dict:
    """A person pressed Send. Adds these to what this adviser already has for the case."""
    with _lock:
        rec = record(team, client_id, case_id)
        _connect(team, client_id, case_id, rec, peer, by)
        rec["queries"] = list(dict.fromkeys([*rec["queries"], *queries_]))
        rec["documents"] = list(dict.fromkeys([*rec["documents"], *documents_]))
        known = {d["draft_id"]: d for d in drafts(team, client_id, case_id)}
        rec["drafts"] = list(dict.fromkeys([*rec["drafts"], *(d for d in drafts_ if d in known)]))
        if progress is not None:
            rec["progress"] = progress
        snap = snapshot(team, client_id, case_id, rec)
        run(team, "share_case", {"peer": rec["peer"], "case": snap})
        rec["last"] = snap
        if queries_:
            _note(rec, f"{by} sent {len(queries_)} question{'s' if len(queries_) != 1 else ''}")
        for name in documents_:
            path = _uploads(team, client_id, case_id) / name
            if not any(d["name"] == name for d in snap["documents"]) or not path.is_file():
                continue
            with vault.real_file(path) as real:    # the sharing program needs a file it can see
                run(team, "send_file", {"peer": rec["peer"], "case": case_id, "doc": _doc_id(name),
                                        "path": str(real), "name": name})
            _note(rec, f"{by} sent {name}")
        # A draft travels again only when its text or its questions have changed, or it was ticked.
        with tempfile.TemporaryDirectory() as tmp:
            for d in _draft_docs(team, client_id, case_id, rec, {q["id"] for q in snap["queries"]}):
                digest = hashlib.sha256(d["body"].encode("utf-8")).hexdigest()
                ticked = any(_draft_doc(i) == d["doc"] for i in drafts_)
                if rec["draft_hash"].get(d["doc"]) == digest and not ticked:
                    continue
                path = Path(tmp) / "draft.json"
                path.write_text(d["body"], encoding="utf-8")
                run(team, "send_file", {"peer": rec["peer"], "case": case_id, "doc": d["doc"],
                                        "path": str(path), "name": d["name"]})
                rec["draft_hash"][d["doc"]] = digest
                _note(rec, f"{by} sent the {d['name'].removesuffix('.json')}")
        if ccm:
            _send_ccm(team, client_id, case_id, rec, again=True)
        _save(team, client_id, case_id, rec)
        return rec


def _send_ccm(team, client_id, case_id, rec: dict, again: bool = False) -> None:
    """The approved CCM, exactly as saved, for their app to show as its page here does. The
    newer one replaces the older one. Source documents it cites are not sent with it."""
    from app.routers.extraction import tables_meta
    case = CaseRepo(team).get(client_id, case_id)
    version = case.ccm_version if case else 0
    if not version or (not again and version <= rec["ccm_sent"] and rec.get("ccm_format") == CCM_FORMAT):
        return
    ccm = CCMRepo(team).get_current(client_id, case_id) or {}
    client = ClientRepo(team).get(client_id).display_name
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / CCM_NAME
        path.write_text(json.dumps({"version": version, "ccm": ccm,
                                    "tables_meta": tables_meta(team, client_id, case_id, ccm)}), encoding="utf-8")
        # The case as last sent, with the CCM listed: nothing else changes on their side.
        snap = rec["last"] or {"id": case_id, "title": case.name, "client": client,
                               "progress": [], "queries": [], "documents": []}
        snap = {**snap, "documents": [*[d for d in snap["documents"] if d["doc"] != CCM_DOC],
                                      {"doc": CCM_DOC, "name": CCM_NAME}]}
        run(team, "share_case", {"peer": rec["peer"], "case": snap})
        run(team, "send_file", {"peer": rec["peer"], "case": case_id, "doc": CCM_DOC,
                                "path": str(path), "name": CCM_NAME})
    rec.update(last=snap, ccm_sent=version, ccm_format=CCM_FORMAT)
    _note(rec, f"Sent CCM v{version}")


def set_auto(team, client_id, case_id, *, peer: str, ccm: bool, by: str) -> dict:
    """The switch for sending each approved CCM. Turning it on sends the current one."""
    with _lock:
        rec = record(team, client_id, case_id)
        if ccm:
            _connect(team, client_id, case_id, rec, peer, by)
        if rec["auto_ccm"] != ccm:
            rec["auto_ccm"] = ccm
            _note(rec, f"{by} turned automatic CCM sending {'on' if ccm else 'off'}")
        if ccm:
            _send_ccm(team, client_id, case_id, rec)
        _save(team, client_id, case_id, rec)
        return rec


def stop(team, client_id, case_id, *, by: str) -> None:
    with _lock:
        rec = record(team, client_id, case_id)
        if rec["enabled"]:
            _stop(team, case_id, rec, by)
            _save(team, client_id, case_id, rec)


# ------------------------------------------------------------- what comes back ---
def _received_dir(team, client_id, case_id) -> Path:
    return paths.case_dir(DEFAULT_FIRM, team, client_id, case_id) / "adviser_files"


def _take(team, event: dict) -> None:
    """One thing the adviser sent. It is only accepted for a case shared with that adviser,
    and an answer only for a question that was shared."""
    case_id = str(event.get("case") or "")
    client_id = _index(team).get(case_id)
    if not client_id:
        return
    rec = record(team, client_id, case_id)
    if not rec["enabled"] or rec["peer"] != event.get("peer"):
        return
    who = event.get("from") or "The adviser"
    if event.get("type") == "answer":
        qid = str(event.get("query") or "")
        if qid not in rec["queries"]:
            return
        number, _, key = qid.partition(":")
        said = str(event.get("answer") or "").strip()
        if said and number.isdigit() and question_list.write_question(
                team, client_id, case_id, int(number), key, said, by=f"{who} (ParaIQ Advisor)"):
            _note(rec, f"{who} answered question {number}")
    elif event.get("type") == "file":
        src = Path(event.get("path") or "")
        if not src.is_file():
            return
        name = security.safe_filename(event.get("name"), fallback="file")
        fid = str(event.get("id"))
        dest = _received_dir(team, client_id, case_id) / fid
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), dest / name)
        rec["received"].append({"id": fid, "name": name, "size": event.get("size", 0), "at": _now(),
                                "added": False,
                                "blocked": Path(name).suffix.lower() in security.BLOCKED_UPLOAD_EXTENSIONS})
        _note(rec, f"{who} dropped {name}")
    _save(team, client_id, case_id, rec)


def sync(team) -> dict:
    """Collect what arrived, then send a newly approved CCM where that switch is on."""
    with _lock:
        out = run(team, "sync")
        done = []
        for event in out["view"]["events"]:
            try:
                _take(team, event)
                done.append(event["id"])
            except Exception:                       # kept, and tried again next time
                log.exception("could not apply something from the adviser")
        if done:
            run(team, "done_events", {"ids": done})
        problems = out.get("problems", [])
        for case_id, client_id in _index(team).items():
            if not CaseRepo(team).get(client_id, case_id):
                continue
            rec = record(team, client_id, case_id)
            if _drop_gone(rec, out["view"]["peers"]):
                _save(team, client_id, case_id, rec)
            if rec["enabled"] and rec["auto_ccm"]:
                try:
                    _send_ccm(team, client_id, case_id, rec)
                except ShareError as e:
                    problems.append(str(e))
                _save(team, client_id, case_id, rec)
        return {"problems": problems}


def add_received(team, client_id, case_id, file_id: str, *, by: str) -> str:
    """Copy a dropped file into the case's documents."""
    with _lock:
        rec = record(team, client_id, case_id)
        item = next((f for f in rec["received"] if f["id"] == file_id), None)
        if not item or item["blocked"]:
            raise ShareError("That file can't be added.")
        src = _received_dir(team, client_id, case_id) / item["id"] / item["name"]
        up = _uploads(team, client_id, case_id)
        up.mkdir(parents=True, exist_ok=True)
        dest, n = up / item["name"], 2
        while dest.exists():                        # never replace a document already there
            dest = up / f"{Path(item['name']).stem} ({n}){Path(item['name']).suffix}"
            n += 1
        shutil.copyfile(src, dest)
        item["added"] = True
        _note(rec, f"{by} added {dest.name} to the documents")
        _save(team, client_id, case_id, rec)
        return dest.name


def overview(team, client_id, case_id, only: str | None = None) -> dict:
    with _lock:
        rec = record(team, client_id, case_id)
        peers = run(team, "view")["view"]["peers"] if helper() else []
        if helper() and _drop_gone(rec, peers):
            _save(team, client_id, case_id, rec)
    saved = disk.read_json(_home(team) / "settings.json", default={}) or {}
    case = CaseRepo(team).get(client_id, case_id)
    out = {"ccm_version": case.ccm_version if case else 0, "available": helper() is not None, "advisers": [], "waiting_to_send": 0, "unconfirmed": 0,
           "store_set": "://" not in saved.get("store", "://"), "share": {k: rec[k] for k in ("enabled", "peer", "queries", "documents", "drafts", "progress", "auto_ccm", "ccm_sent")},
           "drafts": drafts(team, client_id, case_id),
           "queries": queries(team, client_id, case_id, only), "documents": documents(team, client_id, case_id),
           "received": rec["received"][::-1], "activity": rec["activity"][::-1][:30]}
    if out["available"]:
        out["advisers"] = [{k: p[k] for k in ("id", "name", "status", "code")} for p in peers]
        mine = next((p for p in peers if p["id"] == rec["peer"]), None)
        if mine:
            out["waiting_to_send"] = mine["waiting_to_send"]
            out["unconfirmed"] = len(mine["unconfirmed"])
    return out


def remove_adviser(team, peer: str, *, by: str) -> None:
    """Take back every case they hold, then forget them."""
    with _lock:
        for case_id, client_id in _index(team).items():
            if not CaseRepo(team).get(client_id, case_id):
                continue
            rec = record(team, client_id, case_id)
            if rec["peer"] == peer:
                _stop(team, case_id, rec, by)
                _save(team, client_id, case_id, rec)
        run(team, "remove", {"peer": peer})


def hub(team) -> dict:
    """The Sharing page: the advisers, and every case with who it is shared with."""
    saved = disk.read_json(_home(team) / "settings.json", default={}) or {}
    available = helper() is not None
    peers = run(team, "view")["view"]["peers"] if available else []
    names = {p["id"]: p["name"] for p in peers}
    cases = []
    for client in ClientRepo(team).list():
        for case in CaseRepo(team).list(client.client_id):
            rec = record(team, client.client_id, case.case_id)
            shared = bool(rec["enabled"] and rec["peer"] in names)
            cases.append({"client_id": client.client_id, "case_id": case.case_id, "client": client.display_name,
                          "title": case.name, "year": case.year, "created_at": case.created_at, "adviser": names[rec["peer"]] if shared else "",
                          "waiting": sum(1 for f in rec["received"] if not f["added"] and not f["blocked"]),
                          "latest": rec["activity"][-1] if rec["activity"] else None})
    # Shared ones first, the most recently touched at the top.
    cases.sort(key=lambda c: (c["client"].lower(), c["title"].lower()))
    cases.sort(key=lambda c: (bool(c["adviser"]), c["latest"]["at"] if c["latest"] else ""), reverse=True)
    return {"available": available, "store_set": "://" not in saved.get("store", "://"),
            "advisers": [{k: p[k] for k in ("id", "name", "status", "code")} for p in peers], "cases": cases}


def _bucket_link(cloud: dict) -> str:
    """The four Cloudflare values as the one line the sharing program reads. "" if none given."""
    v = {k: str(cloud.get(k, "")).strip() for k in ("endpoint", "bucket", "key_id", "secret")}
    if not any(v.values()):
        return ""
    if not all(v.values()):
        raise ShareError("Fill in all four Cloudflare boxes: endpoint, bucket, access key ID and secret.")
    # Cloudflare shows the endpoint as a web address, sometimes with the bucket on the end.
    host = v["endpoint"].split("://", 1)[-1].split("/", 1)[0]
    return f"r2://{v['key_id']}:{v['secret']}@{host}/{v['bucket']}"


def invite(team, adviser: str, store: str, cloud: dict | None = None) -> str:
    """A Cloudflare bucket is typed each time: every adviser gets their own. Only a
    test folder is remembered, and `store` empty means that one again."""
    saved = disk.read_json(_home(team) / "settings.json", default={}) or {}
    link = _bucket_link(cloud or {})
    folder = "" if link else (store.strip() or saved.get("store", ""))
    if "://" in folder:
        folder = ""
    store = link or folder
    if not store:
        raise ShareError("Say where the locked copies wait: your Cloudflare details, or a folder for testing.")
    from app.core import settings
    firm_name = str(settings.get("PP_FIRM_NAME", "") or "").strip() or "Your paraplanner"
    code = run(team, "invite", {"firm": firm_name, "adviser": adviser, "store": store})["invite"]
    if folder:
        disk.write_json(_home(team) / "settings.json", {"store": folder})
    return code


# ------------------------------------------------------------- in the background ---
def _lock_nodes(_key: bytes) -> None:
    """At the first passphrase: the sharing program rewrites each team's keys locked."""
    if not helper():
        return
    # The database and this run before the names are hidden, so the folders are still real.
    for state in paths.firm_dir(DEFAULT_FIRM).glob("teams/*/adviser_share/node/state.bin"):
        run(state.parents[2].name, "view")
        if not vault.read_raw(state).startswith(vault.MAGIC):
            raise vault.LockError("The sharing program is an older one that can't lock its keys. "
                                  "Update paraiq-advisor, then try again.")


vault.converter(_lock_nodes)


def start_background(every: int = 60) -> None:
    """Collect replies, and do any switched-on sends, while ParaIQ is running."""
    def loop():
        stop = threading.Event()
        while not stop.wait(every):
            try:
                if not helper() or vault.locked():
                    continue
                teams = paths.firm_dir(DEFAULT_FIRM)
                for home in teams.glob("**/adviser_share/cases.json"):
                    sync(home.parent.parent.name)
            except Exception:
                log.exception("adviser sync failed")

    threading.Thread(target=loop, name="adviser-share", daemon=True).start()
