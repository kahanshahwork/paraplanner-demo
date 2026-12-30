"""
A record of advice case made from the case the earlier advice was written on.

WHAT IS COPIED, AND WHAT STAYS BEHIND. The approved client picture is copied, with the
spreadsheets attached to it and the case's source files, so Verify can still show where a
value came from. The advice recorded as issued comes across as earlier advice. The initial
review, the strategy flow, the strategy options and the chats stay where they were: they
belong to the advice already given.

THE SOURCE CASE IS NEVER WRITTEN TO. What it relied on stays as it was.

TWO MARKS, AND THE CODE OWNS BOTH.
  not_rechecked   on a value carried over that nothing since has restated or changed
  earlier         on a goal, direction, scope statement or note carried over
A model reads the marks and never sets or clears them: they are worked out here, by
comparing what went in with what came back. No list of kinds of fact is kept, so every
carried value is treated the same way.
"""
from __future__ import annotations

import copy
import shutil
import uuid
from datetime import date, datetime, timezone
from typing import Optional

from app.core.config import DEFAULT_FIRM
from app.services import extension
from app.storage import disk, paths
from app.storage.repositories import CaseRepo, CCMRepo

KINDS = {"soa": "Statement of Advice", "roa": "Record of Advice"}
_CARRIED_LISTS = ("narratives", "observations")


class Refused(ValueError):
    """The message is for the person."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _case_dir(team: str, client_id: str, case_id: str):
    return paths.case_dir(DEFAULT_FIRM, team, client_id, case_id)


# ------------------------------------------------------------- what was issued ---
def issued(team: str, client_id: str, case_id: str) -> list[dict]:
    return disk.read_json(_case_dir(team, client_id, case_id) / "issued" / "record.json", default=None) or []


def issued_text(team: str, client_id: str, case_id: str, issue_id: str) -> str:
    return (_case_dir(team, client_id, case_id) / "issued" / f"{issue_id}.txt").read_text(encoding="utf-8")


def mark_issued(team: str, client_id: str, case_id: str, *, text: str, kind: str, dated: str,
                name: str, by: str, draft_id: Optional[str] = None) -> dict:
    """Keeps the words the client was given and the picture as it stands now."""
    if kind not in KINDS:
        raise Refused("Say whether this is a Statement of Advice or a Record of Advice.")
    try:
        day = date.fromisoformat((dated or "").strip())
    except ValueError:
        raise Refused("Give the date on the document.") from None
    if day > date.today():
        raise Refused("The date on the document cannot be in the future.")
    if not (text or "").strip():
        raise Refused("There is no text in that document.")
    repo = CCMRepo(team)
    if repo.get_current(client_id, case_id) is None:
        raise Refused("Approve the client information first, so what the advice relied on can be kept.")
    issue_id = f"iss_{uuid.uuid4().hex[:8]}"
    folder = _case_dir(team, client_id, case_id) / "issued"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{issue_id}.txt").write_text(text, encoding="utf-8")
    repo.freeze_for_soa(client_id, case_id, issue_id)
    entry = {"issue_id": issue_id, "kind": kind, "dated": day.isoformat(), "name": name,
             "draft_id": draft_id, "by": by, "at": _now()}
    record = [e for e in issued(team, client_id, case_id) if not (draft_id and e.get("draft_id") == draft_id)]
    record.append(entry)
    record.sort(key=lambda e: (e["dated"], e["at"]))
    disk.write_json(folder / "record.json", record)
    return entry


def unmark(team: str, client_id: str, case_id: str, issue_id: str) -> None:
    record = issued(team, client_id, case_id)
    keep = [e for e in record if e["issue_id"] != issue_id]
    if len(keep) == len(record):
        raise Refused("That record of issue is not on this case.")
    disk.write_json(_case_dir(team, client_id, case_id) / "issued" / "record.json", keep)
    (_case_dir(team, client_id, case_id) / "issued" / f"{issue_id}.txt").unlink(missing_ok=True)


# ----------------------------------------------------------------- the new case ---
def _picture_relied_on(team: str, client_id: str, case_id: str) -> tuple[Optional[dict], str]:
    """The picture kept when the latest advice was issued, else the approved one."""
    record = issued(team, client_id, case_id)
    if record:
        last = record[-1]
        kept = disk.read_json(paths.ccm_snapshot(DEFAULT_FIRM, team, client_id, case_id, last["issue_id"]))
        if kept:
            return kept, last["dated"]
    current = CCMRepo(team).get_current(client_id, case_id)
    return current, str((current or {}).get("_saved_at") or "")[:10]


def _mark_carried(ccm: dict, as_at: str) -> dict:
    out = extension.strip_internal(ccm)
    for key in ("tables", "supplementary"):
        if ccm.get(key) is not None:
            out[key] = copy.deepcopy(ccm[key])
    for area in out.get("areas") or []:
        for p in area.get("parameters") or []:
            if isinstance(p, dict):
                # A value already unchecked keeps the older date it was last known on.
                if not p.get("not_rechecked"):
                    p["not_rechecked"] = as_at
    for key in _CARRIED_LISTS:
        for item in out.get(key) or []:
            if isinstance(item, dict) and not item.get("earlier"):
                item["earlier"] = as_at
    return out


def create_from(team: str, client_id: str, source_id: str, *, name: str, year: str) -> dict:
    from app.models.domain import CaseCreate
    cases = CaseRepo(team)
    source = cases.get(client_id, source_id)
    if not source:
        raise Refused("That case does not exist.")
    picture, as_at = _picture_relied_on(team, client_id, source_id)
    if picture is None:
        raise Refused("Approve the client information on this case first.")
    as_at = as_at or date.today().isoformat()
    case = cases.create(CaseCreate(client_id=client_id, year=year, name=name))
    cases.update(client_id, case.case_id, {"parent_case_id": source_id})

    base = _mark_carried(picture, as_at)
    disk.write_json(_case_dir(team, client_id, case.case_id) / "roa" / "base_ccm.json", base)
    CCMRepo(team).save(client_id, case.case_id, base)

    # The source files and their converted copies, unticked: nothing old is sent again.
    old, new = _case_dir(team, client_id, source_id), _case_dir(team, client_id, case.case_id)
    for folder in ("uploads", "prepared"):
        if (old / folder).is_dir():
            shutil.copytree(old / folder, new / folder, dirs_exist_ok=True)
    from app.routers.extraction import _manifest_path, _selection_path
    manifest = _manifest_path(team, client_id, source_id)
    if manifest.is_file():
        shutil.copy2(manifest, _manifest_path(team, client_id, case.case_id))
        disk.write_json(_selection_path(team, client_id, case.case_id), {"selected": []})
    sync_earlier(team, client_id, case.case_id)
    return cases.get(client_id, case.case_id).model_dump()


def sync_earlier(team: str, client_id: str, case_id: str) -> None:
    """Brings across any advice recorded as issued on the case this one was made from, and
    any that case itself carried. Copies, so removing the source loses nothing. One the
    person removed here is not brought back."""
    from app.services import roa_inputs      # it imports this module
    case = CaseRepo(team).get(client_id, case_id)
    parent = getattr(case, "parent_case_id", None) if case else None
    if not parent or not CaseRepo(team).get(client_id, parent):
        return
    wanted = [(e["issue_id"], {"doc_id": e["issue_id"], "name": e["name"], "kind": e["kind"], "dated": e["dated"],
                               "unread_pages": [], "added_at": e["at"], "by": e["by"], "from_case": parent},
               lambda i=e["issue_id"]: issued_text(team, client_id, parent, i))
              for e in issued(team, client_id, parent)]
    for d in roa_inputs.load(team, client_id, parent, sync=False)["documents"]:
        wanted.append((d["doc_id"], {**d, "from_case": d.get("from_case") or parent},
                       lambda i=d["doc_id"]: roa_inputs.text_of(team, client_id, parent, i)))
    roa_inputs.bring_in(team, client_id, case_id, wanted)


# ------------------------------------------------------- after an update or edit ---
def base_of(team: str, client_id: str, case_id: str) -> Optional[dict]:
    return disk.read_json(_case_dir(team, client_id, case_id) / "roa" / "base_ccm.json")


def linked(team: str, client_id: str, case_id: str) -> bool:
    case = CaseRepo(team).get(client_id, case_id)
    return bool(case and getattr(case, "parent_case_id", None))


def _by_param(ccm: Optional[dict]) -> dict:
    return {p["param_id"]: (a.get("label") or "", p)
            for a in (ccm or {}).get("areas") or [] if isinstance(a, dict)
            for p in a.get("parameters") or [] if isinstance(p, dict) and p.get("param_id")}


def _evidence(p: dict) -> int:
    return len(p.get("provenance") or []) + len(p.get("corroborated_by") or [])


def marks_after_update(before: dict, after: dict, proposed: dict) -> dict:
    """`before` went in, `proposed` is what the model returned and `after` is that once
    repaired. A mark is cleared only where something new speaks to the item."""
    held = _by_param(before)
    said = _by_param(proposed)
    for pid, (_area, p) in _by_param(after).items():
        was = held.get(pid)
        if was is None:
            p.pop("not_rechecked", None)
            continue
        old = was[1]
        # The model's own answer is looked at too: an entry kept as the adviser left it
        # is still restated when a new document gives the same value.
        now = said.get(pid, (None, p))[1]
        restated = (p.get("value"), p.get("status")) != (old.get("value"), old.get("status")) or (
            _evidence(now) > _evidence(old) and now.get("value") == old.get("value"))
        if restated or not old.get("not_rechecked"):
            p.pop("not_rechecked", None)
        else:
            p["not_rechecked"] = old["not_rechecked"]
    for key, ident in (("narratives", "narrative_id"), ("observations", "observation_id")):
        old = {x.get(ident): x for x in before.get(key) or [] if isinstance(x, dict)}
        new = {x.get(ident): x for x in proposed.get(key) or [] if isinstance(x, dict)}
        for item in after.get(key) or []:
            b = old.get(item.get(ident))
            if b is None or not b.get("earlier") or _evidence(new.get(item.get(ident)) or {}) > _evidence(b):
                item.pop("earlier", None)
            else:
                item["earlier"] = b["earlier"]
    return after


def marks_on_save(stored: Optional[dict], incoming: dict) -> dict:
    """A value the person changed by hand is theirs as of today. A mark the person took off
    stays off; one is never added by a save."""
    held = _by_param(stored)
    for pid, (_area, p) in _by_param(incoming).items():
        was = held.get(pid)
        if was is None or (p.get("value"), p.get("status")) != (was[1].get("value"), was[1].get("status")):
            p.pop("not_rechecked", None)
        elif p.get("not_rechecked"):
            p["not_rechecked"] = was[1].get("not_rechecked") or p.pop("not_rechecked")
            if not p["not_rechecked"]:
                p.pop("not_rechecked", None)
    return incoming


# ------------------------------------------------------------------- what changed ---
def _show(p: dict) -> str:
    v = p.get("value")
    if p.get("status") == "conflicted":
        return "two values disagree"
    if v is None or p.get("status") in extension.BLANK:
        return p.get("status") or "blank"
    return str(v)


def compare(base: dict, current: dict) -> dict:
    """What differs between the picture the earlier advice relied on and this one."""
    old, new = _by_param(base), _by_param(current)
    changed, added, removed, unchecked, checked = [], [], [], [], []
    for pid, (area, p) in new.items():
        row = {"param_id": pid, "area": area, "label": p.get("label") or ""}
        if pid not in old:
            added.append({**row, "now": _show(p)})
            continue
        was = old[pid][1]
        if _show(p) != _show(was):
            changed.append({**row, "was": _show(was), "now": _show(p)})
        elif p.get("not_rechecked"):
            unchecked.append({**row, "now": _show(p), "as_at": p["not_rechecked"]})
        else:
            checked.append({**row, "now": _show(p)})
    for pid, (area, p) in old.items():
        if pid not in new:
            removed.append({"param_id": pid, "area": area, "label": p.get("label") or "", "was": _show(p)})
    had = {x.get("narrative_id") for x in base.get("narratives") or []}
    said = [{"text": x.get("verbatim") or "", "kind": x.get("kind") or ""}
            for x in current.get("narratives") or [] if x.get("narrative_id") not in had]
    return {"changed": changed, "added": added, "removed": removed, "unchecked": unchecked,
            "confirmed": checked, "new_narratives": said}


def changes(team: str, client_id: str, case_id: str) -> Optional[dict]:
    base = base_of(team, client_id, case_id)
    if base is None:
        return None
    from app.services import run_history
    current = CCMRepo(team).get_current(client_id, case_id) or base
    good = run_history.latest_good_extraction(team, client_id, case_id)
    out = compare(base, current)
    # New documents read but not yet approved are not in the draft until they are.
    out["unapproved"] = bool(good) and (good.get("saved_at") or "") > (current.get("_saved_at") or "")
    return out


def changes_text(found: dict) -> str:
    """The same comparison, in words, for a run that needs it."""
    out = []
    for title, rows, line in (
            ("Changed", found["changed"], lambda r: f"{r['area']} / {r['label']}: was {r['was']}, now {r['now']}"),
            ("New since the earlier advice", found["added"], lambda r: f"{r['area']} / {r['label']}: {r['now']}"),
            ("No longer held", found["removed"], lambda r: f"{r['area']} / {r['label']}: was {r['was']}"),
            ("Not rechecked since the earlier advice", found["unchecked"],
             lambda r: f"{r['area']} / {r['label']} (as at {r['as_at']})")):
        if rows:
            out.append(f"{title}:\n" + "\n".join(f"- {line(r)}" for r in rows))
    if found["new_narratives"]:
        out.append("Newly said:\n" + "\n".join(f"- {n['text']}" for n in found["new_narratives"]))
    return "\n\n".join(out) or "No difference has been recorded."


LEGEND = ("This case was made from an earlier one. An item marked not_rechecked is as it stood on the date "
          "given and nothing since has confirmed it: it is not a current fact. An item marked earlier belongs "
          "to the earlier advice: it is history, not a direction for this advice unless restated.")


def legend(ccm: Optional[dict]) -> str:
    """Said with the picture only where the marks are present."""
    marked = any(p.get("not_rechecked") for _a, p in _by_param(ccm).values()) or any(
        x.get("earlier") for k in _CARRIED_LISTS for x in (ccm or {}).get(k) or [] if isinstance(x, dict))
    return LEGEND if marked else ""
