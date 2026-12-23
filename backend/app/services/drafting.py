"""
Drafting: the Statement of Advice and record of advice, made in their own section.

WHO OWNS WHAT
  initial review      is the information there? (services/readiness.py)
  strategy options    what is open to this client, and how well each serves (here)
  drafting            writes the document and names what it could not settle (here)
  compliance review   judges the written document only (services/compliance.py)

A draft is one document with its matters beside it. It lives inside its case folder, so
the team walls, backups and deletion that cover a case cover its drafts. Every run is in
the background: it takes minutes and the person may leave the page.

NOTHING HERE HOLDS ADVICE KNOWLEDGE. The kit is the system message; this file only says
which run is being asked for and hands over what the person chose.

A CHANGE NEVER REDRAFTS THE DOCUMENT. A fixes run returns, for each matter, replacement
passages, a request for what is missing or a choice for the adviser. Nothing moves until a
matter is applied, and only where its passages are found exactly once and it states no
figure that nothing held states.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from app.core.config import DEFAULT_FIRM
from app.services import activity, cancel, telemetry
from app.services.artefact_split import SplitStream
from app.services.model_router import router
from app.services.public_error import public_error
from app.storage import disk, paths
from app.storage.repositories import CaseRepo, ClientRepo

log = logging.getLogger("aiq.drafting")

KINDS = {"soa": "Statement of Advice", "roa": "Record of Advice"}
MAX_STEPS = 40
MAX_TEXT = 20000
STEP_KEYS = ("strategy", "amount", "source", "destination", "timing", "note")
KEEP_VERSIONS = 20

_lock = threading.Lock()
_running: dict[str, dict] = {}          # key -> live progress of one background run


class Refused(ValueError):
    """The run cannot start or go on. The message is for the person."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------- storage ---
def _case_dir(team: str, client_id: str, case_id: str) -> Path:
    return paths.case_dir(DEFAULT_FIRM, team, client_id, case_id)


def _draft_dir(team: str, client_id: str, case_id: str, draft_id: Optional[str] = None) -> Path:
    base = _case_dir(team, client_id, case_id) / "drafts"
    if draft_id is None:
        return base
    if not re.fullmatch(r"drf_[0-9a-f_]{8,40}", draft_id):
        raise Refused("That draft does not exist.")
    return base / draft_id


def _draft_file(team, client_id, case_id, draft_id) -> Path:
    return _draft_dir(team, client_id, case_id, draft_id) / "draft.json"


def _save(team: str, rec: dict) -> None:
    disk.write_json(_draft_file(team, rec["client_id"], rec["case_id"], rec["draft_id"]), rec)


def find(team: str, draft_id: str) -> Optional[tuple[str, str]]:
    """(client_id, case_id) of a draft in this team."""
    if not re.fullmatch(r"drf_[0-9a-f_]{8,40}", draft_id or ""):
        return None
    for c in ClientRepo(team).list():
        for k in CaseRepo(team).list(c.client_id):
            if _draft_file(team, c.client_id, k.case_id, draft_id).is_file():
                return c.client_id, k.case_id
    return None


def live(key: str) -> Optional[dict]:
    with _lock:
        got = _running.get(key)
        return {k: v for k, v in got.items() if k not in ("run_id", "user")} if got else None


def get(team: str, client_id: str, case_id: str, draft_id: str) -> Optional[dict]:
    """The record with its live progress. Whether it is running is asked BEFORE the file
    is read: a run saves its result and only then stops being "running"."""
    progress = live(draft_id)
    rec = disk.read_json(_draft_file(team, client_id, case_id, draft_id), default=None)
    if not isinstance(rec, dict):
        return None
    if progress:
        rec["progress"] = progress
    elif rec.get("state") == "running" or rec.get("preparing"):
        if rec.get("state") == "running":
            rec.update(state="failed", error="The app was closed while this draft was being written. Write it again.")
        if rec.pop("preparing", None):
            rec["prepare_error"] = "The app was closed while the fixes were being prepared."
    return rec


def list_drafts(team: str, client_id: Optional[str] = None, case_id: Optional[str] = None) -> list[dict]:
    out = []
    for c in ClientRepo(team).list():
        if client_id and c.client_id != client_id:
            continue
        for k in CaseRepo(team).list(c.client_id):
            if case_id and k.case_id != case_id:
                continue
            for did in disk.list_dirs(_draft_dir(team, c.client_id, k.case_id)):
                try:
                    rec = get(team, c.client_id, k.case_id, did)
                except Refused:
                    continue
                if not rec:
                    continue
                open_ = [i for i in rec.get("issues", []) if i.get("status", "open") in ("open", "answered")]
                out.append({"draft_id": did, "kind": rec["kind"], "state": rec["state"], "at": rec["created_at"],
                            "updated_at": rec.get("updated_at") or rec["created_at"], "by": rec.get("by"),
                            "client_id": c.client_id, "client_name": c.display_name,
                            "case_id": k.case_id, "case_name": k.name,
                            "before_issue": sum(1 for i in open_ if i["level"] == "must"),
                            "other_matters": sum(1 for i in open_ if i["level"] != "must")})
    return sorted(out, key=lambda r: r["updated_at"], reverse=True)


def delete(team: str, client_id: str, case_id: str, draft_id: str) -> None:
    if live(draft_id):
        raise Refused("This draft is being written. Stop it first.")
    shutil.rmtree(_draft_dir(team, client_id, case_id, draft_id), ignore_errors=True)


# ------------------------------------------------------------------- the plan ---
def clean_plan(plan: Optional[dict]) -> dict:
    plan = plan if isinstance(plan, dict) else {}
    steps = []
    for s in (plan.get("steps") or [])[:MAX_STEPS]:
        if not isinstance(s, dict):
            continue
        step = {k: str(s.get(k) or "").strip()[:600] for k in STEP_KEYS}
        if step["strategy"]:
            steps.append(step)
    considered = [str(x).strip()[:600] for x in (plan.get("considered") or [])[:MAX_STEPS] if str(x).strip()]
    return {"scope": str(plan.get("scope") or "").strip()[:4000], "considered": considered, "steps": steps}


def _plan_file(team, client_id, case_id) -> Path:
    return _case_dir(team, client_id, case_id) / "plan.json"


def get_plan(team, client_id, case_id) -> dict:
    return clean_plan(disk.read_json(_plan_file(team, client_id, case_id), default=None))


def save_plan(team, client_id, case_id, plan: dict) -> dict:
    cleaned = clean_plan(plan)
    disk.write_json(_plan_file(team, client_id, case_id), cleaned)
    return cleaned


_LABEL = {"strategy": "Strategy", "amount": "Amount", "source": "Money comes from",
          "destination": "Money goes to", "timing": "When", "note": "Note"}


def plan_text(plan: dict) -> str:
    out = []
    for i, step in enumerate(plan.get("steps") or [], 1):
        out.append(f"Step {i}")
        out += [f"  {_LABEL[k]}: {step[k]}" for k in STEP_KEYS if step.get(k)]
    return "\n".join(out)


# --------------------------------------------------------------- what is sent ---
def _squeeze(text: str) -> str:
    """A run line typed or pasted by anyone is defused: only this file places one."""
    return re.sub(r"===\s*RUN:", "= = RUN:", text or "")


def chat_extract(chats: list[dict]) -> str:
    """What was said in the chosen chats: the person's own messages, and replies from
    chats that discuss. Drafted documents are left out, so nothing already written is
    sent back as though it were fact."""
    blocks = []
    for chat in chats:
        lines = []
        drafting_chat = chat.get("mode") in ("soa", "roa") or (not chat.get("mode") and chat.get("case_id"))
        for m in chat.get("messages", []):
            text = (m.get("content") or "").strip()
            if not text:
                continue
            if m.get("role") == "user":
                lines.append(f"ADVISER: {text}")
            elif not drafting_chat:
                lines.append(f"ASSISTANT: {text}")
        if lines:
            blocks.append(f"--- Chat: {chat.get('title') or 'Untitled'} ---\n" + "\n".join(lines))
    return "\n\n".join(blocks)


def review_answers(review: Optional[dict]) -> str:
    """Answers recorded against the initial review. They are never written into the client
    picture, so the draft would not otherwise see them."""
    out = []
    for coll in ("findings", "confirmations"):
        for item in (review or {}).get(coll, []) or []:
            answer = str(item.get("resolution") or "").strip()
            if answer and item.get("status") != "dismissed":
                q = item.get("query") or item.get("asked_as") or item.get("title") or ""
                out.append(f"- Asked: {q}\n  Answered: {answer}")
    return "\n".join(out)


def review_open(review: Optional[dict]) -> str:
    """Questions already put to the adviser and not yet answered. Sent so that they are
    not raised a second time."""
    out = []
    for coll in ("findings", "confirmations"):
        for item in (review or {}).get(coll, []) or []:
            if item.get("status", "open") == "open" and not str(item.get("resolution") or "").strip():
                q = item.get("title") or item.get("asked_as") or item.get("query") or ""
                if q:
                    out.append(f"- {q}")
    return "\n".join(out)


def instruction_text(kind: str, instructions: str, plan: Optional[dict], answers: str, chats: str,
                     raised: str = "", assessed: bool = False) -> str:
    parts = [f"Draft the {KINDS[kind]} for this case."]
    if instructions.strip():
        parts.append("=== THE ADVISER'S INSTRUCTIONS FOR THIS DRAFT ===\n" + _squeeze(instructions.strip()))
    if plan and plan.get("scope"):
        parts.append("=== SCOPE OF THIS ADVICE, AS THE ADVISER STATES IT ===\n" + _squeeze(plan["scope"]))
    if plan and plan.get("steps"):
        parts.append("=== THE ADVISER'S ORDERED PLAN ===\n" + _squeeze(plan_text(plan)))
    if answers:
        parts.append("=== ANSWERS GIVEN TO THE INITIAL REVIEW ===\n" + _squeeze(answers))
    if raised:
        parts.append("=== MATTERS ALREADY RAISED ===\n" + _squeeze(raised))
    if assessed:
        parts.append("Strategy options have been assessed for this case.")
    if chats:
        parts.append("=== FROM THE CHATS ABOUT THIS CASE ===\n"
                     "The adviser's lines are their directions. Anything else here is context and "
                     "establishes no fact or figure.\n" + _squeeze(chats))
    return "\n\n".join(parts)


def messages(system: str, case_block: str, instruction: str) -> list[dict]:
    return [{"role": "system", "content": system},
            {"role": "user", "content": case_block + "\n\n=== INSTRUCTION ===\n" + instruction}]


# ------------------------------------------------------------ reading the notes ---
_FIELD = re.compile(r"^\s*(?:[-•]\s*)?\**\s*(where|what|do|level)\s*\**\s*:\s*\**\s*(.*)$", re.I)
_LABEL_RE = re.compile(r"^\*\*(.+?)\*\*\s*:?\s*(.*)$")
SKIP_GROUPS = ("about you",)


def _level(said: str, group: str) -> str:
    s = said.strip().strip("`*. ").lower()
    if s.startswith("before"):
        return "must"
    if s.startswith(("worth", "good")):
        return "good"
    return "good" if "suggestion" in group.lower() else "must"   # unknown is never read as minor


def parse_notes(notes: str) -> list[dict]:
    """The adviser notes as separate matters. A matter written without the labelled lines
    (an older draft) keeps all its words under `what`, so nothing is lost."""
    out, group, item, last = [], "", None, None

    def close():
        nonlocal item
        if item:
            where = item.pop("where").strip()
            quoted = re.match(r"^[\"“](.+)[\"”]\.?$", where, re.S)
            item["quote"] = quoted.group(1) if quoted else ""
            item["heading"] = "" if quoted else where.strip("#* ")
            item["level"] = _level(item.pop("said_level"), item["group"])
            item["kind"] = "suggestion" if "suggestion" in item["group"].lower() else "matter"
            item["what"] = item["what"].strip()
            item["do"] = item["do"].strip()
            seed = f"{item['group']}|{item['title']}|{item['what']}"
            item["id"] = "n" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:10]
            while any(x["id"] == item["id"] for x in out):
                item["id"] += "x"
            item["status"] = "open"
            out.append(item)
        item = None

    for line in (notes or "").splitlines():
        head = re.match(r"^#{2,4}\s+(.*)$", line.strip())
        if head:
            close()
            group = head.group(1).strip()
            continue
        if any(group.lower().startswith(s) for s in SKIP_GROUPS) or line.lstrip().startswith("|"):
            close()
            continue
        if re.match(r"^[-*•] ", line):
            close()
            body = line[2:].strip()
            m = _LABEL_RE.match(body)
            title, rest = (m.group(1), m.group(2)) if m else (body[:90], body)
            item = {"group": group, "title": title.strip(" :"), "what": rest, "do": "", "where": "", "said_level": ""}
            last = "what"
            continue
        if item is None or not line.strip():
            continue
        f = _FIELD.match(line)
        if f:
            last = {"level": "said_level"}.get(f.group(1).lower(), f.group(1).lower())
            item[last] = (item[last] + " " + f.group(2)).strip() if item[last] else f.group(2).strip()
        else:
            item[last or "what"] += "\n" + line.strip()
    close()
    return out


def carry_states(old: list[dict], new: list[dict]) -> list[dict]:
    kept = {i["id"]: i for i in old or []}
    for i in new:
        was = kept.get(i["id"])
        if was:
            i["status"], i["answer"] = was.get("status", "open"), was.get("answer", "")
    return new


# ----------------------------------------------------------------- background ---
def _background(key: str, user, label: str, *, team: str, client_id: str, case_id: str, local: bool,
                work: Callable, done: Callable[[dict, Optional[str]], None], wait: bool = False) -> bool:
    """Run `work(token, seen)` in a thread and hand what happened to `done(seen, error)`.
    False when that key is already running: a second press is not a second run."""
    run_id = uuid.uuid4().hex
    with _lock:
        if key in _running:
            return False
        _running[key] = {"stage": "preparing", "chars": 0, "preview": "", "started": _now(),
                         "run_id": run_id, "user": user.user_id}

    def body():
        began, seen, error = time.time(), {}, None
        token = cancel.begin(run_id, user.user_id, label)
        pet = activity.start(user.user_id, label, team_id=team, client_id=client_id, case_id=case_id, local=local)
        try:
            work(token, seen)
            seen["ok"] = True
        except Refused as exc:
            error = str(exc)
        except Exception as exc:                                   # noqa: BLE001
            log.exception("%s failed", label)
            seen.setdefault("error", str(exc))
            error = "It could not be finished. Please run it again."
        try:
            seen["seconds"] = int(time.time() - began)
            done(seen, error)
        finally:
            with _lock:
                _running.pop(key, None)
            cancel.end(run_id)
            activity.finish(pet, "stopped" if seen.get("error") == "cancelled" else "failed" if error else "done")

    t = threading.Thread(target=body, name=f"drafting-{key}", daemon=True)
    t.start()
    if wait:
        t.join()
    return True


def stop(key: str) -> bool:
    with _lock:
        got = _running.get(key)
        if got:
            got["stage"] = "stopping"
    return bool(got) and cancel.cancel(got["run_id"], got["user"])


def _progress(key: str, **k) -> None:
    with _lock:
        if key in _running and _running[key]["stage"] != "stopping":
            _running[key].update(k)


def _ask(key: str, token, seen: dict, *, model_id: str, effort: Optional[str], msgs: list[dict],
         split: bool = False, **extra) -> str:
    """One model call, streamed, with progress. Returns everything the model wrote."""
    text, splitter = "", SplitStream() if split else None
    since = 0
    shown = []
    _progress(key, stage="thinking")
    for ev in router.stream(model_id=model_id, messages=msgs, max_tokens=None, temperature=0.0,
                            reasoning_effort=effort, **extra):
        if token is not None and token.cancelled():
            seen["error"] = "cancelled"
            raise Refused("Stopped before it finished.")
        kind = ev.get("type")
        if kind == "reasoning":
            # That it is reasoning, never what. The screen animates only on this.
            seen["reasoned"] = True
            if not text:
                now = int(time.time() * 1000)
                since = since or now
                _progress(key, stage="reasoning", think_since=since, think_at=now)
        elif kind == "delta":
            text += ev.get("text", "")
            if splitter:
                shown.append(splitter.feed(ev.get("text", "")))
                _progress(key, stage="notes" if splitter.has_artefacts else "writing",
                          chars=len(text), preview="".join(shown))
            else:
                _progress(key, stage="writing", chars=len(text))
        elif kind == "error":
            seen["error"] = ev.get("error")
            seen["meta"] = {"trace": ev.get("trace")}
            raise Refused(public_error(ev.get("error")) or "The service returned an error.")
        elif kind == "done":
            text = ev.get("text") or text
            seen.update(tokens_in=ev.get("tokens_in", 0) or 0, tokens_out=ev.get("tokens_out", 0) or 0,
                        reasoning_tokens=ev.get("reasoning_tokens", 0) or 0,
                        cached_tokens=ev.get("cached_tokens", 0) or 0, finish=ev.get("finish_reason"),
                        meta={"provider": ev.get("provider_name"), "generation_id": ev.get("generation_id"),
                              "finish": ev.get("finish_reason"), "trace": ev.get("trace")})
    if not text.strip():
        raise Refused("It ended without an answer. Please run it again.")
    return text


def record_use(event: str, team: str, user, model_id: str, seen: dict, what: str) -> None:
    try:
        telemetry.record(event, team_id=team, user_id=user.user_id, role=user.role, model=model_id,
                         tokens_in=seen.get("tokens_in", 0), tokens_out=seen.get("tokens_out", 0),
                         reasoning_tokens=seen.get("reasoning_tokens", 0),
                         cached_tokens=seen.get("cached_tokens", 0), ms=seen.get("seconds", 0) * 1000,
                         ok=seen.get("ok", False), error=seen.get("error"),
                         meta={**{k: v for k, v in (seen.get("meta") or {}).items() if v}, "where": what})
    except Exception:                                              # noqa: BLE001
        log.warning("usage could not be recorded", exc_info=True)


# -------------------------------------------------------------------- drafting ---
def create(team: str, client_id: str, case_id: str, *, kind: str, instructions: str, chat_ids: list[str],
           use_plan: bool, by: str, user_id: str) -> dict:
    if kind not in KINDS:
        raise Refused("Choose a Statement of Advice or a record of advice.")
    did = f"drf_{time.strftime('%Y%m%d%H%M%S', time.gmtime())}_{uuid.uuid4().hex[:6]}"
    rec = {"draft_id": did, "client_id": client_id, "case_id": case_id, "kind": kind, "state": "ready",
           "created_at": _now(), "by": by, "user_id": user_id, "instructions": instructions[:MAX_TEXT],
           "chat_ids": chat_ids[:50], "plan": get_plan(team, client_id, case_id) if use_plan else None,
           "document": "", "notes": "", "issues": [], "versions": [], "fixes": {},
           "compliance_review_id": None, "error": None}
    _save(team, rec)
    return rec


def start(team: str, rec: dict, *, msgs: list[dict], model_id: str, effort, user, local: bool,
          event: str, wait: bool = False) -> None:
    rec.update(state="running", error=None)
    _save(team, rec)
    key, out = rec["draft_id"], {}

    def work(token, seen):
        out["text"] = _ask(key, token, seen, model_id=model_id, effort=effort, msgs=msgs, split=True)
        out["finish"] = seen.get("finish")

    def done(seen, error):
        fresh = disk.read_json(_draft_file(team, rec["client_id"], rec["case_id"], key), default=None)
        if not isinstance(fresh, dict):
            return                                  # deleted while it ran: nothing is written back
        if error:
            fresh.update(state="stopped" if seen.get("error") == "cancelled" else "failed", error=error)
        else:
            s = SplitStream()
            s.feed(out["text"])
            s.close()
            fresh.update(state="done", document=s.document, notes=s.issues, raw=out["text"],
                         issues=carry_states(fresh.get("issues"), parse_notes(s.issues)),
                         cut_off=out.get("finish") == "length", fixes={}, prepare_wanted=True, versions=[],
                         compliance_review_id=None)
        fresh.update(reasoned=bool(seen.get("reasoned")), reasoning_tokens=seen.get("reasoning_tokens", 0))
        fresh.update(updated_at=_now(), tokens_in=seen.get("tokens_in", 0), tokens_out=seen.get("tokens_out", 0),
                     seconds=seen.get("seconds", 0))
        _save(team, fresh)
        record_use(event, team, user, model_id, seen, "draft")

    _background(key, user, f"{KINDS[rec['kind']]} draft", team=team, client_id=rec["client_id"],
                case_id=rec["case_id"], local=local, work=work, done=done, wait=wait)


def set_issue(team, client_id, case_id, draft_id, issue_id: str, *, status: Optional[str], answer: Optional[str]) -> dict:
    rec = disk.read_json(_draft_file(team, client_id, case_id, draft_id), default=None)
    item = next((i for i in (rec or {}).get("issues", []) if i["id"] == issue_id), None)
    if not item:
        raise Refused("That matter is not on this draft.")
    if answer is not None:
        item["answer"] = answer[:4000].strip()
        item["status"] = "answered" if item["answer"] else "open"
        (rec.get("fixes") or {}).pop(issue_id, None)          # prepared again with the answer
    if status is not None:
        if status not in ("open", "answered", "dismissed", "settled"):
            raise Refused("Unknown status.")
        item["status"] = status
    rec["updated_at"] = _now()
    _save(team, rec)
    return item


# ----------------------------------------------------------------------- fixes ---
_BLOCK = re.compile(r"^===REPLACE===[ \t]*\n(.*?)\n===WITH===[ \t]*\n(.*?)\n?===END===[ \t]*$", re.S | re.M)
_SECTION = re.compile(r"^===(FIX|NEED|DECIDE) +([^\s=]+)===[ \t]*$", re.M)
_LINE = re.compile(r"^\s*(what|from|why|form|question)\s*:\s*(.*)$", re.I)
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def fix_instruction(document: str, matters: list[dict]) -> str:
    lines = []
    for m in matters:
        lines.append(f"Matter {m['id']}: {m.get('title') or ''}")
        if m.get("group"):
            lines.append(f"  Group: {m['group']}")
        if m.get("what"):
            lines.append(f"  What was found: {m['what']}")
        if m.get("where"):
            lines.append(f"  Where: {m['where']}")
        if m.get("how"):
            lines.append(f"  Correction called for: {m['how']}")
        if m.get("answer"):
            lines.append(f"  The adviser's answer: {m['answer']}")
    return ("=== RUN: PREPARE FIXES ===\n\n=== MATTERS TO MAKE READY ===\n" + _squeeze("\n".join(lines))
            + "\n\n=== CURRENT DOCUMENT ===\n" + _squeeze(document) + "\n=== END OF CURRENT DOCUMENT ===")


def _labelled(body: str) -> dict:
    out, last = {}, None
    for line in body.splitlines():
        m = _LINE.match(line)
        if m:
            last = m.group(1).lower()
            out[last] = m.group(2).strip()
        elif last and line.strip():
            out[last] = f"{out[last]} {line.strip()}".strip()
    return out


def parse_fixes(text: str) -> dict:
    """One entry per matter: the wording, the request or the choice. A section that does
    not hold what its kind needs is left out, so nothing half-made is offered."""
    text = text.replace("\r\n", "\n")
    marks, out = list(_SECTION.finditer(text)), {}
    for i, m in enumerate(marks):
        kind, key = m.group(1), m.group(2)
        body = text[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        if kind == "FIX":
            changes = [{"old": b.group(1), "new": b.group(2)} for b in _BLOCK.finditer(body) if b.group(1)]
            if changes:
                out[key] = {"kind": "ready", "changes": changes}
        else:
            got = _labelled(body)
            if kind == "NEED" and got.get("what"):
                out[key] = {"kind": "need", **{k: got.get(k, "") for k in ("what", "from", "why", "form")}}
            elif kind == "DECIDE" and got.get("question"):
                out[key] = {"kind": "decide", "question": got["question"], "why": got.get("why", "")}
    return out


def _numbers(text: str) -> set[str]:
    out = set()
    for n in _NUMBER.findall(text or ""):
        n = n.replace(",", "")
        if "." in n:
            n = n.rstrip("0").rstrip(".")
        out.add(n.lstrip("0") or "0")
    return out


def new_figures(changes: list[dict], held: str) -> list[str]:
    """Numbers the new wording states that nothing held states. Such wording is never
    applied in one click."""
    written = "\n".join(c["new"] for c in changes)
    written = re.sub(r"(?m)^\s*(?:#+\s*)?\d+[.)]\s", "", written)         # list and heading numbering
    return sorted(_numbers(written) - _numbers(held))


def fix_state(document: str, fix: dict) -> str:
    """Where one prepared matter stands against the document as it is now."""
    if fix.get("kind") != "ready":
        return fix.get("kind") or "missed"
    changes = fix["changes"]
    if fix.get("applied") or all(c["new"] and c["old"] in c["new"] and c["new"] in document for c in changes):
        return "applied"
    if fix.get("unheld"):
        return "figure"
    return "ready" if all(document.count(c["old"]) == 1 for c in changes) else "stale"


def fix_views(rec: dict) -> dict:
    document = rec.get("document", "")
    return {k: {**f, "state": fix_state(document, f)} for k, f in (rec.get("fixes") or {}).items()}


def start_fixes(team: str, rec: dict, matters: list[dict], *, msgs: list[dict], model_id: str, effort,
                user, local: bool, event: str, wait: bool = False) -> None:
    if rec["state"] != "done":
        raise Refused("There is no finished draft to change.")
    if not matters:
        raise Refused("There is nothing to prepare.")
    rec.update(preparing=[m["id"] for m in matters], prepare_wanted=False, prepare_error=None)
    _save(team, rec)
    key, out = rec["draft_id"], {}
    held = rec["document"] + "\n" + "\n".join(str(m.get("content", "")) for m in msgs[1:])

    def work(token, seen):
        out["got"] = parse_fixes(_ask(key, token, seen, model_id=model_id, effort=effort, msgs=msgs))
        if not any(m["id"] in out["got"] for m in matters):
            raise Refused("Nothing came back in a form that could be used. Please try again.")

    def done(seen, error):
        fresh = disk.read_json(_draft_file(team, rec["client_id"], rec["case_id"], key), default=None)
        if not isinstance(fresh, dict):
            return
        fresh.pop("preparing", None)
        if error:
            fresh["prepare_error"] = "Preparing was stopped." if seen.get("error") == "cancelled" else error
        else:
            fixes = fresh.setdefault("fixes", {})
            for m in matters:
                got = out["got"].get(m["id"]) or {"kind": "missed"}
                if got["kind"] == "ready":
                    unheld = new_figures(got["changes"], held)
                    if unheld:
                        got["unheld"] = unheld
                fixes[m["id"]] = {**got, "at": _now()}
        fresh["updated_at"] = _now()
        _save(team, fresh)
        record_use(event, team, user, model_id, seen, "fixes")

    _background(key, user, "Preparing fixes", team=team, client_id=rec["client_id"], case_id=rec["case_id"],
                local=local, work=work, done=done, wait=wait)


def _keep(rec: dict, why: str) -> None:
    rec["versions"] = (rec.get("versions") or [])[-(KEEP_VERSIONS - 1):] + [
        {"at": _now(), "why": why, "document": rec["document"],
         "statuses": {i["id"]: i.get("status", "open") for i in rec.get("issues", [])},
         "applied": [k for k, f in (rec.get("fixes") or {}).items() if f.get("applied")]}]
    rec["compliance_stale"] = bool(rec.get("compliance_review_id"))


def apply_fixes(team, client_id, case_id, draft_id, ids: list[str]) -> dict:
    """Apply the chosen matters one after another, each only if all of its passages are
    still in the document exactly once. One press is one step to undo."""
    rec = disk.read_json(_draft_file(team, client_id, case_id, draft_id), default=None)
    fixes = (rec or {}).get("fixes") or {}
    if live(draft_id) and not (rec or {}).get("preparing"):
        raise Refused("The document is being written. Wait for it or stop it first.")
    document, applied = (rec or {}).get("document", ""), []
    for key in ids:
        fix = fixes.get(key)
        if not fix:
            continue
        state = fix_state(document, fix)
        if state == "ready":
            for c in fix["changes"]:
                document = document.replace(c["old"], c["new"], 1)
            applied.append(key)
        elif state == "applied" and not fix.get("applied"):
            applied.append(key)                       # another matter's wording already settled it
    if not applied:
        raise Refused("Nothing could be applied: the words have changed. Prepare the fixes again.")
    # Two matters settled by the same wording close together.
    done = [fixes[k]["changes"] for k in applied]
    applied += [k for k, f in fixes.items() if k not in applied and f.get("changes") in done]
    _keep(rec, "Fixes applied")
    rec["document"] = document
    for key in applied:
        fixes[key]["applied"] = True
    for i in rec.get("issues", []):
        if i["id"] in applied:
            i["status"] = "settled"
    rec["updated_at"] = _now()
    _save(team, rec)
    return rec


def edit_document(team, client_id, case_id, draft_id, text: str) -> dict:
    """The person's own edit. No model call."""
    rec = disk.read_json(_draft_file(team, client_id, case_id, draft_id), default=None)
    if not rec or rec.get("state") != "done":
        raise Refused("There is no finished draft to edit.")
    if live(draft_id):
        raise Refused("Changes are being written. Wait for them or stop them first.")
    if not text.strip():
        raise Refused("The document cannot be empty.")
    if text != rec["document"]:
        _keep(rec, "Edited by hand")
        rec.update(document=text, updated_at=_now())
        _save(team, rec)
    return rec


def undo(team, client_id, case_id, draft_id) -> dict:
    rec = disk.read_json(_draft_file(team, client_id, case_id, draft_id), default=None)
    if not rec or not rec.get("versions"):
        raise Refused("There is nothing to undo.")
    last = rec["versions"].pop()
    rec["document"] = last["document"]
    for i in rec.get("issues", []):
        i["status"] = last["statuses"].get(i["id"], i.get("status", "open"))
    for k, f in (rec.get("fixes") or {}).items():
        f["applied"] = k in last.get("applied", [])
    rec.update(updated_at=_now(), compliance_stale=bool(rec.get("compliance_review_id")))
    _save(team, rec)
    return rec


def link_review(team, client_id, case_id, draft_id, review_id: str) -> None:
    rec = disk.read_json(_draft_file(team, client_id, case_id, draft_id), default=None)
    if rec:
        rec.update(compliance_review_id=review_id, compliance_stale=False, updated_at=_now())
        _save(team, rec)


# ------------------------------------------------------------ strategy options ---
def _strategy_file(team, client_id, case_id) -> Path:
    return _case_dir(team, client_id, case_id) / "strategy_options.json"


def _strategy_key(case_id: str) -> str:
    return f"strategy-{case_id}"


def get_strategy(team, client_id, case_id) -> dict:
    progress = live(_strategy_key(case_id))
    rec = disk.read_json(_strategy_file(team, client_id, case_id), default=None) or {"state": "none"}
    if progress:
        rec["state"], rec["progress"] = "running", progress
    elif rec.get("state") == "running":
        rec.update(state="failed", error="The app was closed while this was running. Run it again.")
    return rec


def strategy_instruction(plan: dict, answers: str, chats: str, raised: str = "") -> str:
    parts = ["=== RUN: STRATEGY ASSESSMENT ===",
             "=== SCOPE, AS THE ADVISER STATES IT ===\n" + _squeeze(plan.get("scope") or "Not stated.")]
    if plan.get("considered"):
        parts.append("=== STRATEGIES THE ADVISER IS CONSIDERING ===\n"
                     + _squeeze("\n".join(f"- {s}" for s in plan["considered"])))
    if plan.get("steps"):
        parts.append("=== THE ADVISER'S ORDERED PLAN ===\n" + _squeeze(plan_text(plan)))
    if answers:
        parts.append("=== ANSWERS GIVEN TO THE INITIAL REVIEW ===\n" + _squeeze(answers))
    if raised:
        parts.append("=== MATTERS ALREADY RAISED ===\n" + _squeeze(raised))
    if chats:
        parts.append("=== FROM THE CHATS ABOUT THIS CASE ===\n" + _squeeze(chats))
    return "\n\n".join(parts)


def _list(v) -> list:
    return v if isinstance(v, list) else []


def tidy_strategy(text: str) -> dict:
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    body = body[body.find("{"):body.rfind("}") + 1]
    try:
        got = json.loads(body)
    except ValueError as exc:
        raise Refused("The assessment came back in a form that could not be read. Please run it again.") from exc
    rows = [s for s in _list(got.get("strategies")) if isinstance(s, dict) and s.get("name")]
    if not rows:
        raise Refused("The assessment came back with no strategies. Please run it again.")
    for i, s in enumerate(rows):
        s["strategy_id"] = str(s.get("strategy_id") or f"s{i + 1}")
        s["origin"] = "adviser" if s.get("origin") == "adviser" else "suggested"
        for k in ("can_be_done", "in_scope"):
            v = s.get(k) if isinstance(s.get(k), dict) else {}
            s[k] = {"answer": v.get("answer") if v.get("answer") in ("yes", "no") else "undetermined",
                    "reason": str(v.get("reason") or "")}
        if s.get("verdict") not in ("suits", "suits_with_changes", "does_not_suit", "cannot_be_done", "facts_needed"):
            s["verdict"] = "facts_needed"
        for g in _list(s.get("goal_fit")):
            if isinstance(g, dict):
                score = g.get("score")
                g["score"] = score if isinstance(score, int) and 0 <= score <= 4 else None
                g["facts"] = _list(g.get("facts"))
        s["goal_fit"] = [g for g in _list(s.get("goal_fit")) if isinstance(g, dict)]
        s["considerations"] = [c for c in _list(s.get("considerations")) if isinstance(c, dict)]
        for c in s["considerations"]:
            c["facts"] = _list(c.get("facts"))
        s["needs"] = [str(x) for x in _list(s.get("needs"))]
    scope = got.get("scope") if isinstance(got.get("scope"), dict) else {}
    return {"scope": scope, "goals": [g for g in _list(got.get("goals")) if isinstance(g, dict)], "strategies": rows,
            "interactions": [x for x in _list(got.get("interactions")) if isinstance(x, dict)],
            "needed_first": [str(x) for x in _list(got.get("needed_first"))]}


def start_strategy(team: str, client_id: str, case_id: str, *, msgs: list[dict], model_id: str, effort, user,
                   local: bool, event: str, picture_version, wait: bool = False) -> None:
    before = disk.read_json(_strategy_file(team, client_id, case_id), default=None) or {}
    disk.write_json(_strategy_file(team, client_id, case_id), {**before, "state": "running", "error": None})
    key, out = _strategy_key(case_id), {}

    def work(token, seen):
        out["result"] = tidy_strategy(_ask(key, token, seen, model_id=model_id, effort=effort, msgs=msgs,
                                           response_json=True))

    def done(seen, error):
        if not _strategy_file(team, client_id, case_id).parent.is_dir():
            return
        if error:
            rec = {**before, "state": "done" if before.get("result") else "failed", "error": error}
        else:
            rec = {"state": "done", "result": out["result"], "at": _now(), "by": user.display_name or user.username,
                   "picture_version": picture_version, "error": None}
        disk.write_json(_strategy_file(team, client_id, case_id), rec)
        record_use(event, team, user, model_id, seen, "strategy")

    _background(key, user, "Strategy assessment", team=team, client_id=client_id, case_id=case_id,
                local=local, work=work, done=done, wait=wait)


def stop_strategy(case_id: str) -> bool:
    return stop(_strategy_key(case_id))
