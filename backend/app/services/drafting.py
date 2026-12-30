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
import difflib
import secrets
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from app.core.config import DEFAULT_FIRM
from app.services import activity, answers_state, asks, calculator, cancel, money_check, question_list, rounds, set_aside, standard_wording, telemetry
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
    if rec.get("state") == "done":
        question_list.lay_draft(team, client_id, case_id, rec)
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
                            "list": rec.get("list"),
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


# ----------------------------------------------------------------- reasons ---
# Optional, and nothing happens unless it is pressed. It finds directions that carry no
# reason and offers one for the adviser to accept or change. Only a reason that is given or
# accepted reaches the draft, so a case where this is never used is drafted as before.
REASONS_RUN = (
    "=== RUN: REASONS ===\n"
    "Write no document. Take each direction to do something that the client information, the "
    "adviser's plan or their instructions state. For each, say whether a reason for it is stated "
    "by the adviser (given), stated in the client's documents (documents), not stated but drawn "
    "by you only from this client's facts, goals and the rules you hold (proposed), or cannot be "
    "drawn without something only the adviser can tell you (unknown). Never present your own reason as the "
    "adviser's, and never guess what only the adviser knows: ask for it. Mark switch true where "
    "the direction leaves or reduces one product and takes up another.\n"
    'Return only JSON: {"directions": [{"direction": "", "state": "given|documents|proposed|unknown", '
    '"reason": "", "ask": "", "switch": false}]}'
)


def _reasons_file(team, client_id, case_id) -> Path:
    return _case_dir(team, client_id, case_id) / "reasons.json"


def _reasons_key(case_id: str) -> str:
    return f"rsn_{case_id}"


def reasons_instruction(plan: dict, answers: str) -> str:
    parts = [REASONS_RUN]
    if plan.get("steps"):
        parts.append("=== THE ADVISER'S ORDERED PLAN ===\n" + _squeeze(plan_text(plan)))
    if answers:
        parts.append("=== ANSWERS GIVEN TO THE INITIAL REVIEW ===\n" + _squeeze(answers))
    return "\n\n".join(parts)


def tidy_reasons(text: str) -> list[dict]:
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        got = json.loads(body[body.find("{"):body.rfind("}") + 1])
    except ValueError as exc:
        raise Refused("The reasons came back in a form that could not be read. Please run it again.") from exc
    out = []
    for d in _list(got.get("directions")):
        if not isinstance(d, dict) or not str(d.get("direction") or "").strip():
            continue
        direction = str(d["direction"]).strip()[:600]
        state = d.get("state") if d.get("state") in ("given", "documents", "proposed", "unknown") else "unknown"
        out.append({"id": "r" + hashlib.sha1(direction.encode("utf-8")).hexdigest()[:10], "direction": direction,
                    "state": state, "reason": str(d.get("reason") or "").strip()[:2000],
                    "ask": str(d.get("ask") or "").strip()[:600], "switch": bool(d.get("switch")),
                    "accepted": ""})
    return out


def _of_this_round(team, client_id, case_id, path: Path) -> dict:
    """A kept result, or nothing where it was made before the latest fresh reading."""
    rec = disk.read_json(path, default=None) or {}
    if rec.get("at") and rounds.is_earlier(team, client_id, case_id, rec["at"]):
        return {}
    return rec


def get_reasons(team, client_id, case_id) -> dict:
    progress = live(_reasons_key(case_id))
    rec = _of_this_round(team, client_id, case_id, _reasons_file(team, client_id, case_id)) or {"state": "none"}
    if progress:
        rec["state"], rec["progress"] = "running", progress
    elif rec.get("state") == "running":
        rec.update(state="failed", error="The app was closed while this was running. Run it again.")
    rec.setdefault("directions", [])
    return rec


def accept_reason(team, client_id, case_id, reason_id: str, text: str) -> None:
    """The adviser's own words for it, or the proposed one taken as it stands. Empty takes it back."""
    path = _reasons_file(team, client_id, case_id)
    rec = disk.read_json(path, default=None) or {}
    for d in rec.get("directions", []):
        if d["id"] == reason_id:
            d["accepted"] = text.strip()[:2000]
            disk.write_json(path, rec)
            return
    raise Refused("That direction is not in the list any more.")


def confirmed_reasons(team, client_id, case_id) -> str:
    return "\n".join(f"- {d['direction']}\n  Reason: {d['accepted']}"
                     for d in get_reasons(team, client_id, case_id)["directions"] if d.get("accepted"))


def start_reasons(team: str, client_id: str, case_id: str, *, msgs: list[dict], model_id: str, effort, user,
                  local: bool, event: str, wait: bool = False) -> None:
    path = _reasons_file(team, client_id, case_id)
    before = _of_this_round(team, client_id, case_id, path)
    disk.write_json(path, {**before, "state": "running", "error": None})
    key, out = _reasons_key(case_id), {}

    def work(token, seen):
        out["got"] = tidy_reasons(_ask(key, token, seen, model_id=model_id, effort=effort, msgs=msgs,
                                       response_json=True))

    def done(seen, error):
        if not path.parent.is_dir():
            return
        if error:
            rec = {**before, "state": "done" if before.get("directions") else "failed", "error": error}
        else:
            kept = {d["id"]: d["accepted"] for d in before.get("directions", []) if d.get("accepted")}
            for d in out["got"]:
                d["accepted"] = kept.pop(d["id"], "")
            # One accepted before is kept even where this run worded its direction otherwise.
            out["got"] += [d for d in before.get("directions", []) if d["id"] in kept]
            rec = {"state": "done", "directions": out["got"], "at": _now(), "error": None}
        disk.write_json(path, rec)
        record_use(event, team, user, model_id, seen, "reasons")

    _background(key, user, "Checking reasons", team=team, client_id=client_id, case_id=case_id,
                local=local, work=work, done=done, wait=wait)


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
            if answer and item.get("status") != "dismissed" and not item.get("answered_with"):
                q = item.get("query") or item.get("asked_as") or item.get("title") or ""
                out.append(f"- Asked: {q}\n  Answered: {answer}")
    return "\n".join(out)


def review_open(review: Optional[dict]) -> str:
    """Questions put to the adviser and not yet answered, each in full: the matter, every
    question still waiting with its choices and what is held, and why it matters. Sent so
    that they are not raised a second time and not settled by guess."""
    out = []
    titles = {x.get("finding_id") or x.get("confirmation_id"): x.get("title") or x.get("asked_as") or ""
              for coll in ("findings", "confirmations") for x in (review or {}).get(coll, []) or []}
    for coll in ("findings", "confirmations"):
        for item in (review or {}).get(coll, []) or []:
            if not answers_state.still_open(item):
                continue
            title = item.get("title") or item.get("asked_as") or item.get("query") or ""
            if not title:
                continue
            lines = [f"- OPEN: {title}"]
            asked = answers_state.remaining(item) if item.get("asks") else []
            for q in asked:
                lines.append(f"  Asked: {q['ask']}")
                if q.get("options"):
                    lines.append(f"  Choices, none taken: {' | '.join(q['options'])}")
                lines += [f"  Held: {k}" for k in q.get("known") or []]
            if not asked and not item.get("asked_in"):
                q = item.get("query") or item.get("asked_as") or ""
                if q and q != title:
                    lines.append(f"  Asked: {q}")
            if item.get("asked_in"):
                lines.append("  Asked under: " + "; ".join(titles.get(x, x) for x in item["asked_in"]))
            lines += [f"  Held: {h}" for h in item.get("holds") or []]
            lines += [f"  Not held: {m}" for m in item.get("missing_items") or []]
            why = item.get("why") or item.get("means")
            if why:
                lines.append(f"  Why it matters: {why}")
            out.append("\n".join(lines))
    return "\n".join(out)


# Sent above whatever is still open, so that no run takes a side for the adviser.
OPEN_RULE = ("Each matter marked OPEN is not decided. Do not choose an option, a figure or a side for it, and do "
             "not write as though it were answered. Where the document depends on it, say plainly in that place "
             "that it is still to be confirmed, and leave the claim that depends on it unmade.")


# Asks the drafting call to return the wording for its own matters, so no second call is made.
ALSO_WORDING = "=== ALSO RETURN: READY WORDING ==="


def instruction_text(kind: str, instructions: str, plan: Optional[dict], answers: str, chats: str,
                     raised: str = "", assessed: bool = False, reasons: str = "", aside: str = "") -> str:
    parts = [f"Draft the {KINDS[kind]} for this case."]
    if instructions.strip():
        parts.append("=== THE ADVISER'S INSTRUCTIONS FOR THIS DRAFT ===\n" + _squeeze(instructions.strip()))
    if plan and plan.get("scope"):
        parts.append("=== SCOPE OF THIS ADVICE, AS THE ADVISER STATES IT ===\n" + _squeeze(plan["scope"]))
    if plan and plan.get("steps"):
        parts.append("=== THE ADVISER'S ORDERED PLAN ===\n" + _squeeze(plan_text(plan)))
    if answers:
        parts.append("=== ANSWERS GIVEN TO THE INITIAL REVIEW ===\n" + _squeeze(answers))
    if reasons:
        parts.append("=== REASONS THE ADVISER CONFIRMED ===\n" + _squeeze(reasons))
    if raised:
        parts.append("=== MATTERS ALREADY RAISED ===\n" + OPEN_RULE + "\n" + _squeeze(raised))
    if assessed:
        parts.append("Strategy options have been assessed for this case.")
    if chats:
        parts.append("=== FROM THE CHATS ABOUT THIS CASE ===\n"
                     "The adviser's lines are their directions. Anything else here is context and "
                     "establishes no fact or figure.\n" + _squeeze(chats))
    if aside:
        parts.append(aside)
    parts.append(ALSO_WORDING)
    return "\n\n".join(parts)


def messages(system: str, case_block: str, instruction: str) -> list[dict]:
    return [{"role": "system", "content": system},
            {"role": "user", "content": case_block + "\n\n=== INSTRUCTION ===\n" + instruction}]


# ------------------------------------------------------------ reading the notes ---
_FIELD = re.compile(r"^\s*(?:[-•]\s*)?\**\s*(where|what|why|do|level|same as|asked in|ask|answer|known|practice)\s*\**\s*:\s*\**\s*(.*)$", re.I)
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
            item["why"] = item["why"].strip()
            item["asks"] = asks.from_lines("\n".join(item.pop("asked")))
            said = item.pop("asked_in_said", "")
            same = re.search(r"Q\s*(\d+)", item.pop("same_as_said", ""), re.I)
            if same:
                item["same_as"] = f"Q{same.group(1)}"
            seed = f"{item['group']}|{item['title']}|{item['what']}"
            item["id"] = "n" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:10]
            while any(x["id"] == item["id"] for x in out):
                item["id"] += "x"
            item["status"] = "open"
            # "Asked in:" names an earlier matter whose question settles this one too.
            host = next((x for x in out if said and _label(x["title"]) == _label(said.strip(" *.\"“”")) and x["asks"]), None)
            if host:
                item["asked_in"] = [host["id"]]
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
            item = {"group": group, "title": title.strip(" :"), "what": rest, "why": "", "do": "", "where": "", "said_level": "", "asked": []}
            last = "what"
            continue
        if item is None or not line.strip():
            continue
        f = _FIELD.match(line)
        if f and f.group(1).lower() in ("ask", "answer", "known", "practice"):
            item["asked"].append(line.strip())
            last = "asked"
        elif f:
            last = {"level": "said_level", "asked in": "asked_in_said", "same as": "same_as_said"}.get(f.group(1).lower(), f.group(1).lower())
            item[last] = (item.get(last, "") + " " + f.group(2)).strip()
        elif last == "asked":
            item["asked"][-1] += " " + line.strip()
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
                          chars=len(text),
                          preview=standard_wording.MARKER.sub("(standard wording)", "".join(shown)))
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


# ---------------------------------------------------------- figures and money ---
# Asked of the drafting call itself, so checking the money in what was written costs no
# further call.
ALSO_MONEY = (
    "=== ALSO RECORD IN THE TRACE: MONEY ===\n"
    'Give the trace one more key, "money", for the money exactly as the document you wrote moves '
    'it: {"pots": [{"name": "", "amount": 0, "source": ""}], "movements": [{"from": "", "to": "", '
    '"amount": 0, "when": "", "what": ""}]}. A pot is money the advice draws on, with the amount it '
    "holds now or is expected to receive, left out where not known. List every movement the document "
    "recommends or relies on, in order, naming the pot it comes from. Record what the document "
    "says even where the figures do not fit together; do not correct them here."
)


def _figures(key, token, *, team, user, model_id, effort, event, system: str, supplied: str) -> dict:
    """The sums this draft needs, done by the app from the kit's own dated rules. A call that
    fails leaves the draft to be written without them, and says so."""
    rules = calculator.rules_from_prompt(system)
    if not rules:
        return {"calcs": [], "money": [], "failed": False}
    seen, began = {}, time.time()
    ask = [{"role": "system", "content": "You list the sums and the money movements a piece of financial "
                                         "advice needs. You do no arithmetic and write no document."},
           {"role": "user", "content": supplied + "\n\n" + calculator.RUN}]
    try:
        got = calculator.parse(_ask(key, token, seen, model_id=model_id, effort=effort, msgs=ask,
                                    response_json=True))
        seen["ok"] = True
    except Refused:
        if seen.get("error") == "cancelled":
            raise
        got = {}
    finally:
        seen["seconds"] = int(time.time() - began)
        record_use(event, team, user, model_id, seen, "calculations")
    return {"calcs": calculator.work_out(got.get("calculations"), rules, supplied),
            "money": money_check.pots(got.get("money")), "failed": not got}


def _figure_matter(title: str, what: str, *, level: str, do: str, heading: str = "") -> dict:
    return {"group": "Money and figures", "title": title, "what": what, "why": "", "do": do, "quote": "",
            "heading": heading, "level": level, "kind": "matter", "asks": [], "status": "open", "answer": "",
            "id": "m" + hashlib.sha1(f"{title}|{what}".encode("utf-8")).hexdigest()[:10]}


def money_matters(trace: Optional[dict], document: str, figures: dict) -> list[dict]:
    """What does not add up, as matters on the draft. The draft's own account of the money is
    used where it gave one; the check made before writing stands in where it did not."""
    money = (trace or {}).get("money") if isinstance(trace, dict) else None
    found = money_check.pots(money) if money else list(figures.get("money") or [])
    found += money_check.totals(document)
    out = [_figure_matter(f["title"], f["what"], level=f["level"], heading=f.get("heading", ""),
                          do="Correct the amounts, or say which is right, before this is issued.")
           for f in found]
    if figures.get("failed"):
        out.append(_figure_matter("The app could not work out the figures for this draft",
                                  "The request for the sums did not come back in a form the app could use, "
                                  "so no figure was calculated.", level="good",
                                  do="Write the draft again, or add the figures yourself."))
    return out


def start(team: str, rec: dict, *, msgs: list[dict], model_id: str, effort, user, local: bool,
          event: str, wait: bool = False) -> None:
    rec.update(state="running", error=None)
    _save(team, rec)
    key, out = rec["draft_id"], {}

    system, supplied = str(msgs[0].get("content", "")), str(msgs[-1].get("content", ""))
    wording = standard_wording.from_prompt(system)
    figures: dict = {"calcs": [], "money": [], "failed": False}

    def work(token, seen):
        figures.update(_figures(key, token, team=team, user=user, model_id=model_id, effort=effort,
                                event=event, system=system, supplied=supplied.replace(ALSO_WORDING, "")))
        more = [calculator.block(figures["calcs"])]
        if figures["money"]:
            more.append("=== MONEY THAT DOES NOT ADD UP (checked by the app) ===\n"
                        + "\n".join(f"- {f['what']}" for f in figures["money"])
                        + "\nDo not present any of this as affordable or settled. Raise it as a matter.")
        more += [ALSO_MONEY, standard_wording.RUN if wording else ""]
        msgs[-1] = {**msgs[-1], "content": "\n\n".join([supplied, *(x for x in more if x)])}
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
            document, _, unknown = standard_wording.expand(s.document, wording)
            found = money_matters(s.trace_json, document, figures)
            if unknown:
                found.append(_figure_matter("Some standard wording could not be put in",
                                            "The draft named wording that is not held: "
                                            + ", ".join(unknown) + ".", level="good",
                                            do="Check those places in the document."))
            issues = carry_states(fresh.get("issues"), parse_notes(s.issues) + found)
            set_aside.apply(set_aside.read(team, rec["client_id"], rec["case_id"]), issues)
            held = document + "\n" + "\n".join(str(m.get("content", "")) for m in msgs[1:])
            ready = standard_wording.expand(s.ready, wording)[0]
            fresh.update(state="done", document=document, notes=s.issues, raw=out["text"], issues=issues,
                         calculations=figures["calcs"],
                         # Cut inside the wording leaves the document and its matters whole.
                         cut_off=out.get("finish") == "length" and not s.ready,
                         fixes=draft_wording(ready, issues, held), versions=[], compliance_review_id=None)
        fresh.update(reasoned=bool(seen.get("reasoned")), reasoning_tokens=seen.get("reasoning_tokens", 0))
        fresh.update(updated_at=_now(), tokens_in=seen.get("tokens_in", 0), tokens_out=seen.get("tokens_out", 0),
                     seconds=seen.get("seconds", 0))
        _save(team, fresh)
        record_use(event, team, user, model_id, seen, "draft")

    _background(key, user, f"{KINDS[rec['kind']]} draft", team=team, client_id=rec["client_id"],
                case_id=rec["case_id"], local=local, work=work, done=done, wait=wait)


def set_issue(team, client_id, case_id, draft_id, issue_id: str, *, status: Optional[str], answer: Optional[str],
              parts: Optional[dict] = None, by: str = "") -> dict:
    rec = disk.read_json(_draft_file(team, client_id, case_id, draft_id), default=None)
    item = next((i for i in (rec or {}).get("issues", []) if i["id"] == issue_id), None)
    if not item:
        # A compliance finding on this draft is not one of its matters; its input is kept here.
        if rec and issue_id.startswith("c") and answer is not None:
            rec.setdefault("inputs", {})[issue_id] = answer[:4000].strip()
            if parts:
                held = rec.setdefault("input_parts", {}).setdefault(issue_id, {})
                held.update(parts)
            _save(team, rec)
            held = question_list.compliance_link(team, client_id, case_id, issue_id)
            if held:
                where = (team, client_id, case_id, "compliance", *held)
                if parts:
                    question_list.write(*where, parts=parts, by=by)
                else:
                    question_list.write(*where, whole=answer, by=by)
            return {"id": issue_id, "answer": rec["inputs"][issue_id]}
        raise Refused("That matter is not on this draft.")
    complete = True
    if parts:
        # The questions on screen are those of the prepared request where it has its own.
        later = ((rec.get("fixes") or {}).get(issue_id) or {}).get("asks")
        held = {"asks": later or item.get("asks"), "parts": item.get("parts")}
        answer, complete = answers_state.set_parts(held, parts)
        item["parts"], item["partial"] = held["parts"], bool(answer) and not complete
        from app.services import practice
        practice.record(team, client_id, held["asks"], held["parts"], by=by)
    elif answer is not None:
        item.pop("parts", None)
        item.pop("partial", None)
    if answer is not None:
        item["answer"] = answer[:4000].strip()
        item["status"] = "answered" if item["answer"] and complete else "open"
        # Wording made from the earlier answer is dropped. The request itself stays on screen.
        if complete and ((rec.get("fixes") or {}).get(issue_id) or {}).get("kind") == "ready":
            rec["fixes"].pop(issue_id)
    if status is not None:
        if status not in ("open", "answered", "dismissed", "settled"):
            raise Refused("Unknown status.")
        item["status"] = status
    if parts or answer is not None:
        _settle_issues(rec)
    rec["updated_at"] = _now()
    _save(team, rec)
    where = (team, client_id, case_id, "draft", draft_id, issue_id)
    if parts:
        question_list.write(*where, parts=parts, by=by)
    elif answer is not None:
        question_list.write(*where, whole=answer, by=by)
    if status in ("open", "answered"):
        question_list.unaside(*where)
    return item


def _settle_issues(rec: dict) -> None:
    """A matter whose question is asked under another takes that answer, and loses it with it."""
    by_id = {i["id"]: i for i in rec.get("issues", [])}
    for d in rec.get("issues", []):
        hosts = [by_id[x] for x in d.get("asked_in") or [] if x in by_id]
        if not hosts or d.get("asks") or d.get("status") in ("dismissed", "settled"):
            continue
        if all(h.get("status") == "answered" for h in hosts):
            d.update(status="answered", answered_with=True,
                     answer="\n".join(f"Answered with “{h['title']}”: {h.get('answer', '')}" for h in hosts))
        elif d.pop("answered_with", None):
            d.update(status="open", answer="")


# ----------------------------------------------------------------------- fixes ---
def _label(text: str) -> str:
    return re.sub(r"\W+", " ", text or "").strip().lower()


def draft_wording(ready: str, issues: list[dict], held: str) -> dict:
    """The wording and requests that came with the draft, each under its matter. One whose
    label matches no matter is left out; that matter can still be prepared on request."""
    by_label = {_label(i["title"]): i["id"] for i in issues}
    out, loose = {}, []
    for label, got in parse_fixes(ready or "").items():
        key = by_label.get(_label(label))
        if key:
            out[key] = _checked(got, held)
        else:
            loose.append((label, got))
    # A label written a little differently still belongs to its matter, so that it is not
    # left without its wording: most of the words of one are in the other.
    for label, got in loose:
        said = set(_label(label).split())
        score, key = max(((len(said & set(t.split())) / max(1, min(len(said), len(t.split()))), i)
                          for t, i in by_label.items() if i not in out), default=(0, None))
        if score >= 0.75 and len(said) > 1:
            out[key] = _checked(got, held)
    return out


def _from_review(fix) -> Optional[dict]:
    """The ready wording a compliance run returned for one finding, or nothing if it does
    not hold what its kind needs."""
    if not isinstance(fix, dict):
        return None
    said = lambda *keys: {k: str(fix.get(k) or "").strip() for k in keys}       # noqa: E731
    if fix.get("kind") == "ready":
        changes = [{"old": str(c["old"]), "new": str(c.get("new") or "")} for c in fix.get("changes") or []
                   if isinstance(c, dict) and c.get("old")]
        return {"kind": "ready", "changes": changes} if changes else None
    asked = asks.clean(fix.get("asks"))
    if fix.get("kind") == "need" and (said("what")["what"] or asked):
        got = said("what", "from", "why", "form")
        return {"kind": "need", **got, "what": got["what"] or asks.joined(asked), "asks": asked}
    if fix.get("kind") == "decide" and (said("question")["question"] or asked):
        got = said("question", "why")
        return {"kind": "decide", **got, "question": got["question"] or asks.joined(asked), "asks": asked}
    return None


def keep_review_fixes(team, client_id, case_id, draft_id, review_id: str, result: dict, held: str = "") -> int:
    """Puts the wording that came with a compliance run on the draft it checked, each under
    the name the report page gives that finding, so nothing has to be asked for again."""
    rec = disk.read_json(_draft_file(team, client_id, case_id, draft_id), default=None)
    if not rec or rec.get("state") != "done":
        return 0
    found = [(e.get("entry_id"), e.get("fix")) for e in result.get("ledger", [])]
    found += [(t.get("trace_id"), t.get("fix")) for t in result.get("source_trace", [])]
    found += [(f"sum-{n}", x.get("fix")) for n, x in enumerate(
        x for x in result.get("cross_checks", []) if isinstance(x, dict) and x.get("agrees") is False)]
    for name in ("good", "best"):
        entries = result.get({"good": "good_to_have", "best": "best_practice"}[name], [])
        found += [(f"{name}-{n}", p.get("fix")) for n, p in enumerate(entries)]
    held = rec["document"] + "\n" + held
    fixes, kept = rec.setdefault("fixes", {}), 0
    for item, raw in found:
        fix = _from_review(raw)
        if fix and item:
            fixes[f"c{review_id[-6:]}-{item}"[:40]] = {**_checked(fix, held), "made_from": ""}
            kept += 1
    _save(team, rec)
    return kept


def _checked(got: dict, held: str) -> dict:
    if got["kind"] == "ready":
        unheld = new_figures(got["changes"], held)
        if unheld:
            got["unheld"] = unheld
    return {**got, "at": _now()}


_BLOCK = re.compile(r"^===REPLACE===[ \t]*\n(.*?)\n===WITH===[ \t]*\n(.*?)\n?===END===[ \t]*$", re.S | re.M)
_SECTION = re.compile(r"^===(FIX|NEED|DECIDE) +(.+?)===[ \t]*$", re.M)
_LINE = re.compile(r"^\s*(what|from|why|form|question|ask|answer|known)\s*:\s*(.*)$", re.I)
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
            got, asked = _labelled(body), asks.from_lines(body)
            if kind == "NEED" and (got.get("what") or asked):
                out[key] = {"kind": "need", **{k: got.get(k, "") for k in ("what", "from", "why", "form")}, "asks": asked}
                out[key]["what"] = out[key]["what"] or asks.joined(asked)
            elif kind == "DECIDE" and (got.get("question") or asked):
                out[key] = {"kind": "decide", "question": got.get("question") or asks.joined(asked),
                            "why": got.get("why", ""), "asks": asked}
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
                user, local: bool, event: str, wait: bool = False, apply: bool = False) -> None:
    """`apply` is the adviser's one press that puts their inputs into the document: what comes
    back ready, and states no unheld figure, goes in as a single step that can be undone."""
    if rec["state"] != "done":
        raise Refused("There is no finished draft to change.")
    if not matters:
        raise Refused("There is nothing to prepare.")
    rec.update(preparing=[m["id"] for m in matters], prepare_error=None)
    _save(team, rec)
    key, out = rec["draft_id"], {}
    worked = calculator.block(rec.get("calculations") or [])
    if worked:
        msgs[-1] = {**msgs[-1], "content": worked + "\n\n" + str(msgs[-1].get("content", ""))}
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
                # `from` is the input this was made from, so the same input is not sent twice.
                fixes[m["id"]] = {**_checked(out["got"].get(m["id"]) or {"kind": "missed"}, held),
                                  "made_from": m.get("answer") or ""}
            if apply:
                _apply(fresh, [m["id"] for m in matters], "Your inputs added")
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
    if not rec or not _apply(rec, ids, "Fixes applied"):
        raise Refused("Nothing could be applied: the words have changed. Prepare the fixes again.")
    _save(team, rec)
    return rec


def _apply(rec: dict, ids: list[str], why: str) -> list[str]:
    fixes = rec.get("fixes") or {}
    document, applied = rec.get("document", ""), []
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
        return []
    # Two matters settled by the same wording close together.
    done = [fixes[k]["changes"] for k in applied]
    applied += [k for k, f in fixes.items() if k not in applied and f.get("changes") in done]
    _keep(rec, why)
    rec["document"] = document
    for key in applied:
        fixes[key]["applied"] = True
    for i in rec.get("issues", []):
        if i["id"] in applied:
            i["status"] = "settled"
    rec["updated_at"] = _now()
    return applied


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
        _keep_comments_placed(rec.get("comments") or [], rec["document"], text)
        rec.update(document=text, updated_at=_now())
        _save(team, rec)
    return rec


def _letters(text: str) -> tuple[str, list[int]]:
    """A text as its letters and digits only, each knowing where it sat."""
    at = [i for i, ch in enumerate(text) if ch.isalnum()]
    return "".join(text[i].lower() for i in at), at


def _keep_comments_placed(comments: list[dict], old: str, new: str) -> None:
    """An edit that rewrites commented words would leave the comment pointing at nothing.
    It moves to the passage that replaced them."""
    was, now = _letters(old)[0], _letters(new)[0]
    before, after = old.split("\n"), new.split("\n")
    ops = None
    for c in comments:
        quote = _letters(c.get("quote", ""))[0]
        if not quote or quote in now or quote not in was:
            continue
        seen, line = 0, 0
        for line, text in enumerate(before):
            seen += len(_letters(text)[0])
            if seen > was.index(quote):
                break
        ops = ops or difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
        for tag, i1, i2, j1, j2 in ops:
            if i1 <= line < i2:
                found = next((x for x in after[min(j1 + line - i1, max(j1, j2 - 1)):] if _letters(x)[0]), "")
                c.update(quote=re.sub(r"[*_#|>`]", "", found).strip()[:300], before="")
                break


WHOLE = "uall"                       # the custom instructions, which point at no passage


def save_comment(team, client_id, case_id, draft_id, comment_id: Optional[str], *, text: str,
                 quote: str = "", before: str = "") -> dict:
    """The person's own comment on words they selected. Saved only: it goes to the AI with
    the one press, and never by itself."""
    rec = disk.read_json(_draft_file(team, client_id, case_id, draft_id), default=None)
    if not rec or rec.get("state") != "done":
        raise Refused("There is no finished draft to comment on.")
    comments = rec.setdefault("comments", [])
    held = next((c for c in comments if c["id"] == comment_id), None)
    if comment_id and not held and comment_id != WHOLE:
        raise Refused("That comment is not on this draft.")
    text = text.strip()[:4000]
    if comment_id == WHOLE and not held:                  # the box for the whole document
        held = {"id": WHOLE, "quote": "", "before": "", "text": "", "at": _now()}
        comments.append(held)
    if held:
        (rec.get("fixes") or {}).pop(comment_id, None)        # what was made from the old words
        if text:
            held["text"] = text
        else:
            comments.remove(held)
    elif text and quote.strip():
        comments.append({"id": f"u{secrets.token_hex(4)}", "text": text, "quote": quote.strip()[:1500],
                         "before": before[-80:], "at": _now()})
    else:
        raise Refused("Select some words and write the comment.")
    rec["updated_at"] = _now()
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
    rec = _of_this_round(team, client_id, case_id, _strategy_file(team, client_id, case_id)) or {"state": "none"}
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
        parts.append("=== MATTERS ALREADY RAISED ===\n" + OPEN_RULE + "\n" + _squeeze(raised))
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
        s["directed"] = s.get("directed") is True
        s["readiness"] = s.get("readiness") if s.get("readiness") in ("ready", "depends", "not_allowed") else ""
        why = s.get("why") if isinstance(s.get("why"), dict) else {}
        source = why.get("source") if why.get("source") in ("adviser", "documents", "proposed") else "proposed"
        s["why"] = {"source": source, "text": str(why.get("text") or "")}
        for k in ("depends_on", "ask_adviser"):
            s[k] = [str(x) for x in _list(s.get(k))]
        for k in ("works_if", "ruled_out_if", "amount", "source", "destination"):
            s[k] = str(s.get(k) or "")
        for g in s["goal_fit"]:
            high = g.get("score_high")
            g["score_high"] = high if isinstance(high, int) and g["score"] is not None and g["score"] < high <= 4 else None
    scope = got.get("scope") if isinstance(got.get("scope"), dict) else {}
    return {"scope": scope, "goals": [g for g in _list(got.get("goals")) if isinstance(g, dict)], "strategies": rows,
            "interactions": [x for x in _list(got.get("interactions")) if isinstance(x, dict)],
            "needed_first": [str(x) for x in _list(got.get("needed_first"))]}


def start_strategy(team: str, client_id: str, case_id: str, *, msgs: list[dict], model_id: str, effort, user,
                   local: bool, event: str, picture_version, wait: bool = False) -> None:
    before = _of_this_round(team, client_id, case_id, _strategy_file(team, client_id, case_id))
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
    stopped = stop(_check_key(case_id))
    return stop(_strategy_key(case_id)) or stopped


# ----------------------------------------------- the check of added strategies ---
def _check_file(team, client_id, case_id) -> Path:
    return _case_dir(team, client_id, case_id) / "strategy_check.json"


def _check_key(case_id: str) -> str:
    return f"strategy-check-{case_id}"


def _name(text: str) -> str:
    return " ".join((text or "").lower().split())


def added_strategies(plan: dict, result: Optional[dict]) -> list[str]:
    """Strategies in the adviser's flow that the client's own notes did not direct. Those the
    notes direct are checked by the initial review, so they are not checked twice."""
    directed = {_name(s["name"]) for s in (result or {}).get("strategies", []) if s.get("directed")}
    out, seen = [], set(directed)
    for step in plan.get("steps") or []:
        if _name(step["strategy"]) not in seen:
            seen.add(_name(step["strategy"]))
            out.append(step["strategy"])
    return out


def get_check(team, client_id, case_id) -> dict:
    """The check as it stands against the plan: a dropped strategy takes its questions with it."""
    progress = live(_check_key(case_id))
    rec = _of_this_round(team, client_id, case_id, _check_file(team, client_id, case_id)) or {"state": "none"}
    if progress:
        rec["state"], rec["progress"] = "running", progress
    elif rec.get("state") == "running":
        rec.update(state="failed", error="The app was closed while this was running. Run it again.")
    added = added_strategies(get_plan(team, client_id, case_id), get_strategy(team, client_id, case_id).get("result"))
    wanted = {_name(n) for n in added}
    kept = [s for s in rec.get("strategies", []) if _name(s["name"]) in wanted]
    rec["strategies"] = kept
    rec["unchecked"] = [n for n in added if _name(n) not in {_name(s["name"]) for s in kept}]
    if kept and not progress:
        question_list.lay_check(team, client_id, case_id, rec)
    return rec


def check_instruction(names: list[str], answers: str, raised: str) -> str:
    parts = ["=== RUN: STRATEGY CHECK ===",
             "=== ADDED STRATEGIES ===\n" + _squeeze("\n".join(f"- {n}" for n in names))]
    if answers:
        parts.append("=== ANSWERS GIVEN TO THE INITIAL REVIEW ===\n" + _squeeze(answers))
    if raised:
        parts.append("=== QUESTIONS ALREADY PUT ===\n" + OPEN_RULE + "\n" + _squeeze(raised))
    return "\n\n".join(parts)


def tidy_check(text: str) -> list[dict]:
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        got = json.loads(body[body.find("{"):body.rfind("}") + 1])
    except ValueError as exc:
        raise Refused("The check came back in a form that could not be read. Please run it again.") from exc
    out = []
    for s in _list(got.get("strategies")):
        if not isinstance(s, dict) or not s.get("name"):
            continue
        questions = []
        for q in _list(s.get("questions")):
            if isinstance(q, dict) and q.get("what"):
                item = {k: str(q.get(k) or "") for k in ("what", "from", "why", "form", "already_asked")}
                item["id"] = "q" + hashlib.sha1(f"{s['name']}|{item['what']}".encode("utf-8")).hexdigest()[:10]
                item["answer"] = ""
                questions.append(item)
        out.append({"name": str(s["name"]), "allowed": s.get("allowed") if s.get("allowed") in ("yes", "no") else "undetermined",
                    "reason": str(s.get("reason") or ""), "questions": questions})
    if not out:
        raise Refused("The check came back empty. Please run it again.")
    return out


def start_check(team: str, client_id: str, case_id: str, *, msgs: list[dict], model_id: str, effort, user,
                local: bool, event: str, wait: bool = False) -> None:
    path = _check_file(team, client_id, case_id)
    before = _of_this_round(team, client_id, case_id, path)
    disk.write_json(path, {**before, "state": "running", "error": None})
    key, out = _check_key(case_id), {}

    def work(token, seen):
        out["got"] = tidy_check(_ask(key, token, seen, model_id=model_id, effort=effort, msgs=msgs,
                                     response_json=True))

    def done(seen, error):
        if not path.parent.is_dir():
            return
        if error:
            rec = {**before, "state": "done" if before.get("strategies") else "failed", "error": error}
        else:
            # What the adviser already typed stays with its question.
            typed = {q["id"]: q["answer"] for s in before.get("strategies", []) for q in s["questions"] if q.get("answer")}
            for s in out["got"]:
                for q in s["questions"]:
                    q["answer"] = typed.get(q["id"], "")
            rec = {"state": "done", "strategies": out["got"], "at": _now(), "error": None}
        disk.write_json(path, rec)
        record_use(event, team, user, model_id, seen, "strategy check")

    _background(key, user, "Checking added strategies", team=team, client_id=client_id, case_id=case_id,
                local=local, work=work, done=done, wait=wait)


def answer_check(team, client_id, case_id, question_id: str, answer: str) -> None:
    path = _check_file(team, client_id, case_id)
    rec = disk.read_json(path, default=None) or {}
    for s in rec.get("strategies", []):
        for q in s["questions"]:
            if q["id"] == question_id:
                q["answer"] = answer[:4000].strip()
                disk.write_json(path, rec)
                question_list.write(team, client_id, case_id, "check", "check", question_id, whole=q["answer"])
                return
    raise Refused("That question is not on this case.")


def check_answers(check: dict) -> str:
    """Only for strategies still in the plan: get_check has already dropped the rest."""
    return "\n".join(f"- Asked: {q['what']}\n  Answered: {q['answer']}"
                     for s in check.get("strategies", []) for q in s["questions"] if q.get("answer"))


def used_suggestion(plan: Optional[dict], result: Optional[dict]) -> bool:
    """Whether a strategy that was only suggested is in the plan the draft is written to.
    Looking at suggestions, or taking none, changes nothing about the draft."""
    offered = {_name(s["name"]) for s in (result or {}).get("strategies", []) if s.get("origin") == "suggested"}
    return any(_name(step["strategy"]) in offered for step in (plan or {}).get("steps") or [])
