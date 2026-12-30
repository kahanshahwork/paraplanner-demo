"""
The shape of the client picture around the model's answer.

The model writes each matter once, as `statement` with `sources`, and lists on each
value every document that states it. It leaves out what the app can fill. The rest
of the app reads `verbatim`, `source` and `corroborated_by`, so those are filled
here. Pictures saved earlier (`verbatim` and `source` only) read the same way.

Standard library only.
"""
from __future__ import annotations

import copy

_OLD_GROUPING = "matters"      # pictures saved while matters were listed beside the narratives


def _dicts(items) -> list[dict]:
    return [x for x in items or [] if isinstance(x, dict)]


def sources_of(narrative: dict) -> list[dict]:
    """Every document passage behind a narrative, whichever shape it was saved in."""
    many = _dicts(narrative.get("sources"))
    if many:
        return many
    one = narrative.get("source")
    return [one] if isinstance(one, dict) and one else []


def settle(ccm: dict) -> dict:
    """→ a copy with everything the app fills. Running it again changes nothing."""
    if not isinstance(ccm, dict):
        return ccm
    out = copy.deepcopy(ccm)
    out.pop(_OLD_GROUPING, None)
    for n in _dicts(out.get("narratives")):
        said = str(n.get("statement") or "").strip() or str(n.get("verbatim") or "")
        if said:
            n["statement"] = n["verbatim"] = said
        sources = sources_of(n)
        if sources:
            n["sources"] = sources
            n["source"] = dict(sources[0])
        n.setdefault("status", "as_written")
        n.setdefault("authored_by", "model")
    for a in _dicts(out.get("areas")):
        for p in _dicts(a.get("parameters")):
            stated = [s.get("doc_id") for s in _dicts(p.get("provenance")) if s.get("doc_id")]
            also = list(p.get("corroborated_by") or [])
            also += [d for d in stated[1:] if d != stated[0]]
            p["corroborated_by"] = list(dict.fromkeys(also))
            p.setdefault("authored_by", "model")
            p.setdefault("canonical_ref", None)
            p.setdefault("conflict", None)
            if isinstance(p["conflict"], dict):
                p["conflict"].setdefault("resolution", None)
    for o in _dicts(out.get("observations")):
        o.setdefault("acknowledged", False)
    return out


def _narratives(ccm: dict, drop: str) -> dict:
    """A copy without the fields that only repeat another, for the text a model reads."""
    out = copy.deepcopy(ccm)
    out.pop(_OLD_GROUPING, None)
    for n in _dicts(out.get("narratives")):
        if n.get("statement") and n.get("statement") == n.get("verbatim"):
            n.pop(drop)
        if n.get("sources"):
            n.pop("source", None)
    return out


# What the app fills for itself. Sending it back would only be copied into the answer,
# which has a fixed length.
_FILLED = {"authored_by": "model", "acknowledged": False, "status": "as_written",
           "canonical_ref": None, "derived_from": None, "answered_ref": None,
           "conflict": None, "register_note": None, "unit": None}


def _bare(item: dict) -> None:
    for k, v in _FILLED.items():
        if k in item and item[k] is v or (k in item and isinstance(v, str) and item[k] == v):
            del item[k]


def for_update(ccm: dict) -> dict:
    """What the reading model sees when it extends a picture: the names it writes,
    without what the app fills. Anything the adviser set stays."""
    out = _narratives(ccm, "verbatim")
    for n in _dicts(out.get("narratives")):
        _bare(n)
    for o in _dicts(out.get("observations")):
        _bare(o)
    for a in _dicts(out.get("areas")):
        for p in _dicts(a.get("parameters")):
            _bare(p)
            for row in _dicts(p.get("provenance")):
                for k in ("page", "as_at"):
                    if k in row and row[k] is None:
                        del row[k]
    return out


def for_later(ccm: dict) -> dict:
    """What the later stages read: the names their resources use."""
    out = _narratives(ccm, "statement")
    for d in _dicts(out.get("documents")):
        d.pop("parts", None)
    return out
