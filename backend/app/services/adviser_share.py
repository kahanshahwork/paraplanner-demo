"""The shared case space with an adviser ("ParaIQ Advisor").

Sharing a case only opens the space. Nothing is in it until a person ticks it. What is
ticked is turned into one picture of the case and sent, locked, by the sharing program
(`paraiq-share`, built from the paraiq-advisor repository). Every change to it goes the
same way, so the adviser's copy stays in step. What comes back is an answer to a shared
question, which goes on the case's one question list, or a file the adviser dropped, which
waits under the case until someone adds it to the documents.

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
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.core import security
from app.core.config import DEFAULT_FIRM
from app.services import question_list
from app.storage import disk, paths
from app.storage.repositories import CaseRepo, ClientRepo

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


def run(team: str, cmd: str, args: dict | None = None) -> dict:
    exe = helper()
    if not exe:
        raise ShareError("The sharing program isn't installed yet (backend\\bin\\paraiq-share.exe).")
    with _lock:
        try:
            done = subprocess.run([str(exe), str(_home(team) / "node"), cmd],
                                  input=json.dumps(args or {}), capture_output=True, text=True,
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
            "sent": {}, "pushed": "", "activity": [], "received": []}
    return {**base, **got}


def _save(team, client_id, case_id, rec: dict) -> None:
    rec["activity"] = rec["activity"][-100:]
    disk.write_json(_case_file(team, client_id, case_id), rec)


def _index(team) -> dict:
    return disk.read_json(_home(team) / "cases.json", default={}) or {}


def _note(rec: dict, text: str) -> None:
    rec["activity"].append({"at": _now(), "text": text})


# ------------------------------------------------------------- what can be shared ---
def queries(team, client_id, case_id) -> list[dict]:
    """Every question on the case's one list that isn't set aside."""
    out = []
    for m in question_list.matters(team, client_id, case_id):
        if m["aside"] or not m["current"]:
            continue
        for a in m["asks"]:
            out.append({"id": f"{m['number']}:{a['key']}", "number": question_list.letters(m, a),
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


def snapshot(team, client_id, case_id, rec: dict) -> dict:
    """Exactly what the adviser gets. Anything not ticked is not in it."""
    case = CaseRepo(team).get(client_id, case_id)
    client = ClientRepo(team).get(client_id)
    wanted = set(rec["queries"])
    have = {d["name"] for d in documents(team, client_id, case_id) if not d["too_large"]}
    return {
        "id": case_id,
        "title": case.name,
        "client": client.display_name if client else "",
        "progress": _progress(team, client_id, case) if rec["progress"] else [],
        "queries": [q for q in queries(team, client_id, case_id) if q["id"] in wanted],
        "documents": [{"doc": _doc_id(n), "name": n} for n in rec["documents"] if n in have],
    }


def push(team, client_id, case_id, rec: dict) -> None:
    """Send the picture and any newly ticked (or changed) documents."""
    if not rec["enabled"] or not rec["peer"]:
        return
    snap = snapshot(team, client_id, case_id, rec)
    mark = hashlib.sha256(json.dumps(snap, sort_keys=True).encode()).hexdigest()
    if mark != rec["pushed"]:
        run(team, "share_case", {"peer": rec["peer"], "case": snap})
        rec["pushed"] = mark
    listed = {d["name"] for d in snap["documents"]}
    rec["sent"] = {n: v for n, v in rec["sent"].items() if n in listed}
    for name in listed:
        path = _uploads(team, client_id, case_id) / name
        stamp = f"{path.stat().st_size}:{path.stat().st_mtime_ns}"
        if rec["sent"].get(name) != stamp:
            run(team, "send_file", {"peer": rec["peer"], "case": case_id, "doc": _doc_id(name),
                                    "path": str(path), "name": name})
            rec["sent"][name] = stamp
            _note(rec, f"Sent {name}")


def configure(team, client_id, case_id, *, enabled: bool, peer: str, queries_: list[str],
              documents_: list[str], progress: bool, by: str) -> dict:
    with _lock:
        rec = record(team, client_id, case_id)
        if rec["enabled"] and rec["peer"] and (not enabled or peer != rec["peer"]):
            try:
                run(team, "unshare", {"peer": rec["peer"], "case": case_id})
            except ShareError as e:
                log.warning("could not tell the adviser app: %s", e)
            rec.update(pushed="", sent={})
            _note(rec, f"{by} stopped sharing")
        if enabled:
            state = run(team, "view")["view"]
            who = next((p for p in state["peers"] if p["id"] == peer and p["status"] == "paired"), None)
            if not who:
                raise ShareError("Choose an adviser whose code you have checked.")
            if peer != rec["peer"] or not rec["enabled"]:
                _note(rec, f"{by} opened sharing with {who['name']}")
                rec.update(pushed="", sent={})
        rec.update(enabled=enabled, peer=peer if enabled else "", queries=list(queries_),
                   documents=list(documents_), progress=progress)
        _save(team, client_id, case_id, rec)
        index = _index(team)
        index[case_id] = client_id
        disk.write_json(_home(team) / "cases.json", index)
        push(team, client_id, case_id, rec)
        _save(team, client_id, case_id, rec)
        return rec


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
    """Collect what arrived, then send whatever has changed on the shared cases."""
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
            if rec["enabled"]:
                try:
                    push(team, client_id, case_id, rec)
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


def overview(team, client_id, case_id) -> dict:
    rec = record(team, client_id, case_id)
    saved = disk.read_json(_home(team) / "settings.json", default={}) or {}
    out = {"available": helper() is not None, "advisers": [], "waiting_to_send": 0, "unconfirmed": 0,
           "store_set": bool(saved.get("store")), "share": {k: rec[k] for k in ("enabled", "peer", "queries", "documents", "progress")},
           "queries": queries(team, client_id, case_id), "documents": documents(team, client_id, case_id),
           "received": rec["received"][::-1], "activity": rec["activity"][::-1][:30]}
    if out["available"]:
        peers = run(team, "view")["view"]["peers"]
        out["advisers"] = [{k: p[k] for k in ("id", "name", "status", "code")} for p in peers]
        mine = next((p for p in peers if p["id"] == rec["peer"]), None)
        if mine:
            out["waiting_to_send"] = mine["waiting_to_send"]
            out["unconfirmed"] = len(mine["unconfirmed"])
    return out


def invite(team, adviser: str, store: str) -> str:
    """`store` empty means the one used last time."""
    saved = disk.read_json(_home(team) / "settings.json", default={}) or {}
    store = store.strip() or saved.get("store", "")
    if not store:
        raise ShareError("Say where the locked copies wait: a folder for testing, or the Azure container link.")
    code = run(team, "invite", {"firm": DEFAULT_FIRM, "adviser": adviser, "store": store})["invite"]
    disk.write_json(_home(team) / "settings.json", {"store": store})
    return code


# ------------------------------------------------------------- in the background ---
def start_background(every: int = 10) -> None:
    """Keep shared cases in step while ParaIQ is running."""
    def loop():
        stop = threading.Event()
        while not stop.wait(every):
            try:
                if not helper():
                    continue
                teams = paths.firm_dir(DEFAULT_FIRM)
                for home in teams.glob("**/adviser_share/cases.json"):
                    sync(home.parent.parent.name)
            except Exception:
                log.exception("adviser sync failed")

    threading.Thread(target=loop, name="adviser-share", daemon=True).start()
