"""
Extending a picture: new documents arrive after a client picture exists.

THE CHOICE THE OWNER MADE. The model is given the existing picture AND the new
documents and returns ONE complete picture (comprehension kit C.12 / G-13),
rather than the app extracting the new documents alone and stitching the result
on with rules. Reading both together is what lets a repeated fact be recognised
as one fact however it is worded, which no matching rule in this file could do.

WHAT THIS FILE IS FOR, GIVEN THAT. A model asked to return a whole picture can
drop something, re-word something the adviser settled, or let an id collide, and
nothing about the reply would say so. The kit tells the model not to; this file
CHECKS that it did not, and puts right the things that cannot be left wrong:

  * the adviser's own work comes back exactly as it was (authored_by advisor,
    a resolved conflict, an answered value) — taken from the picture the run
    started from, never from the model's version of it;
  * an acknowledgement is carried forward only while the thing is still blank;
  * nothing the picture held is silently lost — a person, a document, a goal, a
    value the update left out is put back and REPORTED, so the adviser can delete
    a true duplicate in one click instead of never finding out a fact vanished;
  * a repeated id is made unique, because Verify keys rows by id.

Nothing here decides what a document means. It compares the picture that went in
with the picture that came out and reports the difference.
"""
from __future__ import annotations

import copy
import json

from app.services import picture
from typing import Any

BLANK = ("not_held", "not_disclosed", "unknown")
_MAX_ITEMS = 400

# The one instruction that accompanies an extension. Principle only, like
# COMPREHENSION_INSTRUCTION: the method lives in the kit (C.12, G-13), so this
# says what is being asked and points at nothing the kit does not already hold.
EXTEND_INSTRUCTION = (
    "Below are an EXISTING PICTURE for ONE client case, already built (and possibly "
    "already checked by the adviser), and NEW DOCUMENTS that arrived after it was built. "
    "Produce the single COMPLETE JSON client picture per the output spec, extending the "
    "existing picture with what the new documents add, exactly as the resource's rules for "
    "extending a picture (C.12) and its guards (G-13) require. Keep every existing id; "
    "the adviser's own work comes back exactly as it arrived.\n\n"
    "COMPLETENESS IS STILL MANDATORY for the new documents (Guard G10): record every value "
    "and statement they make, whether or not it seems significant, and name them on each "
    "entry they state. Return ONLY the JSON object, and the whole picture, not only what "
    "is new."
)


# The same run for a picture carried from earlier advice (roa_case marks it). Method is the
# kit's (C.13); this only says which run it is.
DATED_INSTRUCTION = (
    "Below are an EXISTING PICTURE carried from earlier advice to this client, marked with the "
    "date each item was last known, and NEW DOCUMENTS that arrived since. Produce the single "
    "COMPLETE JSON client picture per the output spec, bringing it up to date exactly as the "
    "resource's rules for a dated update (C.13) and its guards require. Keep every existing id; "
    "the adviser's own work comes back exactly as it arrived.\n\n"
    "COMPLETENESS IS STILL MANDATORY for the new documents (Guard G10). Return ONLY the JSON "
    "object, and the whole picture, not only what is new."
)


def strip_internal(ccm: dict) -> dict:
    """The picture as the model should see it: no bookkeeping the app added when
    it was saved (_version, _saved_at …)."""
    out = copy.deepcopy(ccm)
    for k in [k for k in out if isinstance(k, str) and k.startswith("_")]:
        out.pop(k, None)
    # The attached spreadsheets are the app's, not part of what the model extends:
    # they can be large, and the model must neither read nor rewrite them.
    out.pop("tables", None)
    out.pop("supplementary", None)        # likewise, with the pages it keeps
    return out


def existing_picture_text(base: dict) -> str:
    return ("===== EXISTING PICTURE (JSON) — context for extending, not a source =====\n"
            + json.dumps(picture.for_update(strip_internal(base)), ensure_ascii=False, indent=1)
            + "\n===== END EXISTING PICTURE =====")


# ------------------------------------------------------------------ helpers ---
def _is_protected(item: dict) -> bool:
    """Work only the adviser can have done. Returned exactly as it arrived."""
    if not isinstance(item, dict):
        return False
    if item.get("authored_by") == "advisor":
        return True
    conflict = item.get("conflict")
    if isinstance(conflict, dict) and conflict.get("resolution") not in (None, ""):
        return True
    if item.get("status") == "answered" or item.get("answered_ref"):
        return True
    return False


def _added(before, after) -> list:
    """Every passage held before, then any the update names that was not."""
    out, have = [], set()
    for s in list(before or []) + list(after or []):
        if isinstance(s, dict) and (s.get("doc_id"), s.get("excerpt")) not in have:
            have.add((s.get("doc_id"), s.get("excerpt")))
            out.append(copy.deepcopy(s))
    return out


def _by_id(items, key) -> dict:
    out = {}
    for it in items or []:
        if isinstance(it, dict) and it.get(key):
            out.setdefault(it[key], it)
    return out


def _short(p: dict) -> str:
    st = p.get("status") or ""
    v = p.get("value")
    if st in BLANK or v is None:
        return st or "blank"
    return f"{v}" + (f" ({st})" if st and st != "established" else "")


def _params(ccm: dict):
    for a in ccm.get("areas") or []:
        if isinstance(a, dict):
            for p in a.get("parameters") or []:
                if isinstance(p, dict):
                    yield a, p


def _ensure_unique_ids(ccm: dict, notes: list) -> None:
    seen = set()
    for a, p in _params(ccm):
        pid = p.get("param_id")
        if not pid:
            continue
        if pid in seen:
            n = 2
            while f"{pid}_{n}" in seen:
                n += 1
            notes.append({"type": "id_repeated", "area": a.get("label") or "",
                          "param_id": f"{pid}_{n}", "label": p.get("label") or "",
                          "note": "The update used the same id twice; the second was renamed."})
            p["param_id"] = f"{pid}_{n}"
            pid = p["param_id"]
        seen.add(pid)


# --------------------------------------------------------------- reconcile ----
def reconcile(base: dict, merged: dict) -> tuple[dict, dict]:
    """Compare the picture that went in (`base`) with the one that came out
    (`merged`), repair what must not be left wrong, and describe the difference.

    Returns (merged_after_repair, report). `merged` is not modified."""
    out = copy.deepcopy(merged) if isinstance(merged, dict) else {}
    for key in ("subjects", "areas", "narratives", "observations", "documents"):
        if not isinstance(out.get(key), list):
            out[key] = []
    items: list[dict] = []
    counts = {k: 0 for k in (
        "added_parameters", "added_narratives", "added_observations", "added_subjects",
        "added_documents", "corroborated", "filled_blanks", "now_conflicting",
        "changed", "kept_as_you_left_it", "restored")}

    base_params = {p["param_id"]: (a, p) for a, p in _params(base) if p.get("param_id")}

    # ---- parameters in both: protect the adviser's work, carry acknowledgements
    for a, p in list(_params(out)):
        pid = p.get("param_id")
        if pid not in base_params:
            continue
        ba, bp = base_params[pid]
        if _is_protected(bp):
            if (p.get("value"), p.get("status")) != (bp.get("value"), bp.get("status")) \
                    or (p.get("conflict") or {}).get("resolution") != (bp.get("conflict") or {}).get("resolution"):
                counts["kept_as_you_left_it"] += 1
                if bp.get("acknowledged"):
                    bp = dict(bp, acknowledged=False)     # there is something new to look at
                items.append({"type": "kept_as_you_left_it", "area": a.get("label") or "",
                              "param_id": pid, "label": bp.get("label") or "",
                              "was": _short(bp), "now": _short(p),
                              "note": "Your own entry was kept exactly; the update proposed something different."})
            else:
                bp = dict(bp, provenance=_added(bp.get("provenance"), p.get("provenance")))
            p.clear()
            p.update(copy.deepcopy(bp))
            continue
        # nothing that stated it before is lost: the update is not sent what the app fills
        also = list(dict.fromkeys(list(bp.get("corroborated_by") or []) + list(p.get("corroborated_by") or [])))
        if also:
            p["corroborated_by"] = also
        if (p.get("value"), p.get("status")) == (bp.get("value"), bp.get("status")):
            both = _added(bp.get("provenance"), p.get("provenance"))
            if both:
                p["provenance"] = both
        if bp.get("acknowledged") and p.get("status") in BLANK:
            p["acknowledged"] = True

    # ---- observations: an acknowledgement stays acknowledged
    base_obs = _by_id(base.get("observations"), "observation_id")
    for o in out["observations"]:
        bo = base_obs.get(o.get("observation_id")) if isinstance(o, dict) else None
        if bo is not None:
            if _is_protected(bo):
                o.clear(); o.update(copy.deepcopy(bo))
            elif bo.get("acknowledged"):
                o["acknowledged"] = True

    # ---- narratives and subjects the adviser authored return as they arrived
    for coll, key in (("narratives", "narrative_id"), ("subjects", "subject_id")):
        bmap = _by_id(base.get(coll), key)
        for it in out[coll]:
            b = bmap.get(it.get(key)) if isinstance(it, dict) else None
            if b is not None and _is_protected(b):
                # the adviser's wording stays; a new document saying it again is still cited
                also = _added(picture.sources_of(b), picture.sources_of(it)) if coll == "narratives" else []
                it.clear(); it.update(copy.deepcopy(b))
                if also:
                    it["sources"] = also

    # ---- a narrative keeps every passage it already had
    before = _by_id(base.get("narratives"), "narrative_id")
    for n in out["narratives"]:
        b = before.get(n.get("narrative_id")) if isinstance(n, dict) else None
        if b is None or _is_protected(b):
            continue
        both = _added(picture.sources_of(b), picture.sources_of(n))
        if both:
            n["sources"] = both

    # ---- nothing lost: put back what the update left out
    def restore(coll, key, label_of, what):
        have = {it.get(key) for it in out[coll] if isinstance(it, dict)}
        for b in base.get(coll) or []:
            if isinstance(b, dict) and b.get(key) and b[key] not in have:
                out[coll].append(copy.deepcopy(b))
                counts["restored"] += 1
                items.append({"type": "restored", "area": what, "param_id": b[key],
                              "label": label_of(b), "was": "", "now": "",
                              "note": "The update left this out; it has been put back. Delete it if it is a duplicate."})

    restore("subjects", "subject_id", lambda b: b.get("display_name") or b["subject_id"], "Person")
    restore("documents", "doc_id", lambda b: b.get("filename") or b["doc_id"], "Document")
    restore("narratives", "narrative_id", lambda b: (b.get("verbatim") or "")[:80], "Goals and narratives")
    restore("observations", "observation_id", lambda b: (b.get("text") or "")[:80], "Observations")

    out_ids = {p.get("param_id") for _a, p in _params(out)}
    areas_by_id = _by_id(out["areas"], "area_id")
    areas_by_label = {(a.get("label") or "").strip().lower(): a for a in out["areas"] if isinstance(a, dict)}
    for pid, (ba, bp) in base_params.items():
        if pid in out_ids:
            continue
        target = areas_by_id.get(ba.get("area_id")) or areas_by_label.get((ba.get("label") or "").strip().lower())
        if target is None:
            target = {k: v for k, v in ba.items() if k != "parameters"}
            target["parameters"] = []
            out["areas"].append(target)
            areas_by_id[target.get("area_id")] = target
        target.setdefault("parameters", []).append(copy.deepcopy(bp))
        counts["restored"] += 1
        items.append({"type": "restored", "area": ba.get("label") or "", "param_id": pid,
                      "label": bp.get("label") or "", "was": _short(bp), "now": "",
                      "note": "The update left this out; it has been put back. Delete it if it is a duplicate."})

    # ---- ids must be unique, or Verify cannot tell two rows apart
    _ensure_unique_ids(out, items)

    # ---- describe what changed, comparing the repaired picture with the base
    added_param_ids, touched = [], []
    for a, p in _params(out):
        pid = p.get("param_id")
        if pid not in base_params:
            counts["added_parameters"] += 1
            added_param_ids.append(pid)
            continue
        _ba, bp = base_params[pid]
        was, now = _short(bp), _short(p)
        bs, ns = bp.get("status"), p.get("status")
        if ns == "conflicted" and bs != "conflicted":
            counts["now_conflicting"] += 1
            items.append({"type": "now_conflicting", "area": a.get("label") or "", "param_id": pid,
                          "label": p.get("label") or "", "was": was, "now": "two values now disagree",
                          "note": "A new document states a different value. Both are kept for you to choose."})
            touched.append(pid)
            if "acknowledged" in p:
                p["acknowledged"] = False      # a new disagreement is to be looked at
        elif bs in BLANK and ns in ("established", "derived"):
            counts["filled_blanks"] += 1
            items.append({"type": "filled_blank", "area": a.get("label") or "", "param_id": pid,
                          "label": p.get("label") or "", "was": was, "now": now,
                          "note": "A new document now states this."})
            touched.append(pid)
            if "acknowledged" in p:
                p["acknowledged"] = False      # it was an acknowledged absence; it is a value now
        elif bs == "established" and ns == "established" and bp.get("value") != p.get("value"):
            counts["changed"] += 1
            items.append({"type": "value_changed", "area": a.get("label") or "", "param_id": pid,
                          "label": p.get("label") or "", "was": was, "now": now,
                          "note": "The value changed without being marked as a disagreement. Check it."})
            touched.append(pid)
            if "acknowledged" in p:
                p["acknowledged"] = False
        elif bs != ns and not _is_protected(bp):
            counts["changed"] += 1
            items.append({"type": "status_changed", "area": a.get("label") or "", "param_id": pid,
                          "label": p.get("label") or "", "was": was, "now": now,
                          "note": "Its standing changed."})
            touched.append(pid)
        else:
            gained = len(p.get("provenance") or []) > len(bp.get("provenance") or []) or \
                len(p.get("corroborated_by") or []) > len(bp.get("corroborated_by") or [])
            if gained:
                counts["corroborated"] += 1
                touched.append(pid)

    for coll, ckey, ids in (("narratives", "added_narratives", "narrative_id"),
                            ("observations", "added_observations", "observation_id"),
                            ("subjects", "added_subjects", "subject_id")):
        have = {x.get(ids) for x in (base.get(coll) or []) if isinstance(x, dict)}
        counts[ckey] = sum(1 for x in out[coll] if isinstance(x, dict) and x.get(ids) not in have)
    have_docs = {x.get("doc_id") for x in (base.get("documents") or []) if isinstance(x, dict)}
    new_docs = [x.get("filename") or x.get("doc_id") for x in out["documents"]
                if isinstance(x, dict) and x.get("doc_id") not in have_docs]
    counts["added_documents"] = len(new_docs)

    report = {
        "counts": counts,
        "added_param_ids": added_param_ids,
        "touched_param_ids": touched,
        "added_documents": new_docs,
        "items": items[:_MAX_ITEMS],
        "items_truncated": len(items) > _MAX_ITEMS,
    }
    return out, report
