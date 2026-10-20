"""
Spreadsheets kept whole beside the picture.

WHY THIS EXISTS. A workbook goes to the extraction model as a Markdown grid and
the model decides which parameters to take from it. That is right for the
picture, and it means the picture never holds the rest — a cashflow projection
keeps "inflation" and "return", but not the years and the flows that the
strategy was modelled on. The readiness review and the SoA chat read the CCM and
nothing else, so they never saw them.

WHAT THIS DOES. The run that read a workbook ALSO attaches the whole workbook to
the picture, as a `tables` section the app owns:

    "tables": [ {table_id, name, rel_path, rendered, doc_id, src_hash, prepared_at,
                 uploaded_at, attached_at, md, grid, authored_by: "app"} ]

  md    the very Markdown the extraction model read (what the later models get);
  grid  the structured sheet-by-sheet grid the preview shows (what a person sees);
  doc_id the document id the model gave the workbook, which is how the parameters
         it took from the workbook are found: nothing is stored per parameter, so
         an edited, added or deleted parameter can never leave a stale link.

THE MODEL NEVER WRITES IT, NEVER SEES IT AT EXTRACTION. It is stripped from the
existing picture an addition sends, and it is attached AFTER the model's answer.

A TABLE MATCHES THE PARAMETERS READ FROM IT, BY CONSTRUCTION. Only the run that
read a workbook attaches (or replaces) its table. A workbook revised later shows
as "updated since" until it is read again; nothing swaps a table under parameters
that came from the earlier version. The earlier table is not lost: every run is
archived whole (run_history).

WHAT THE LATER MODELS GET. The CCM text carries a slim index (which tables
exist, which document, which parameter ids) and, after the CCM, one block per
table: the parameters taken from it, then the full Markdown. Bounded: past a
token budget the tables that do not fit are named and left out of the model text
— never cut in half — and the app says so on the Verify and CCM screens.

Standard library only; no model, no network.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Iterable, Optional

TABLES_KEY = "tables"

# Total estimated tokens of attached tables a later model is sent. A forty-year
# cashflow is a few thousand; this is generous, and exists so one enormous
# workbook cannot quietly swell every turn of a chat.
BUDGET_TOKENS = 60_000

# Parameters named in a table's block. A workbook can be the source of hundreds.
PARAM_LIST_CAP = 60

_EXTS = (".md", ".xlsx", ".xlsm", ".xls")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def table_id_for(rel_path: str) -> str:
    return "t_" + hashlib.md5((rel_path or "").encode("utf-8")).hexdigest()[:10]


def _est_tokens(text: str) -> int:
    """The same weighting the readiness preflight uses (punctuation-dense text
    runs far above len/4). Kept here so this module has no import of readiness,
    which imports half the app."""
    if not text:
        return 0
    dense = sum(1 for ch in text if not ch.isalnum() and not ch.isspace())
    return int(len(text) / 4 + dense / 3)


def _stem(name: str) -> str:
    n = (name or "").strip().lower()
    changed = True
    while changed:
        changed = False
        for e in _EXTS:
            if n.endswith(e):
                n = n[: -len(e)]
                changed = True
    return n


def tables_of(ccm: Optional[dict]) -> list[dict]:
    t = (ccm or {}).get(TABLES_KEY)
    return [x for x in t if isinstance(x, dict) and x.get("table_id")] if isinstance(t, list) else []


# ------------------------------------------------------------------ linking ---
def link_documents(ccm: dict) -> None:
    """Set each table's `doc_id` to the document the model named for that
    workbook. Matched by the converted file name the model was shown (exact), then
    by the original name, then by name without extension. No match leaves None:
    the table is still attached; the picture simply holds nothing traced to it."""
    docs = [d for d in (ccm.get("documents") or []) if isinstance(d, dict) and d.get("doc_id")]
    for t in tables_of(ccm):
        want_exact = {(t.get("rendered") or "").lower(), (t.get("name") or "").lower()} - {""}
        want_stem = {_stem(t.get("rendered")), _stem(t.get("name"))} - {""}
        found = None
        for d in docs:
            if (d.get("filename") or "").strip().lower() in want_exact:
                found = d["doc_id"]
                break
        if found is None:
            for d in docs:
                if _stem(d.get("filename")) in want_stem:
                    found = d["doc_id"]
                    break
        t["doc_id"] = found


def _doc_ids_of(p: dict) -> set[str]:
    out: set[str] = set()
    for pr in p.get("provenance") or []:
        if isinstance(pr, dict) and pr.get("doc_id"):
            out.add(pr["doc_id"])
    conflict = p.get("conflict")
    if isinstance(conflict, dict):
        for v in conflict.get("values") or []:
            if isinstance(v, dict) and v.get("doc_id"):
                out.add(v["doc_id"])
    return out


def linked_params(ccm: dict, table: dict) -> list[dict]:
    """The parameters in the picture taken from this workbook, read from the
    provenance they already carry."""
    did = table.get("doc_id")
    if not did:
        return []
    subj = {s.get("subject_id"): s.get("display_name") for s in (ccm.get("subjects") or [])
            if isinstance(s, dict)}
    out = []
    for a in ccm.get("areas") or []:
        if not isinstance(a, dict):
            continue
        for p in a.get("parameters") or []:
            if isinstance(p, dict) and did in _doc_ids_of(p):
                owner = p.get("owner")
                out.append({"param_id": p.get("param_id"), "label": p.get("label") or "",
                            "owner": "joint" if owner == "joint" else (subj.get(owner) or owner or ""),
                            "area": a.get("label") or "", "area_id": a.get("area_id")})
    return out


# ------------------------------------------------------------------ attach ----
def _read_grid(rf) -> Optional[dict]:
    name = getattr(rf, "preview_name", "") or ""
    if not name:
        return None
    try:
        return json.loads((rf.path.parent / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def attach(ccm: dict, rendered, base_ccm: Optional[dict] = None) -> tuple[dict, dict]:
    """→ (ccm with `tables`, report). `rendered` is the RenderResult the model was
    sent. Tables of workbooks read in THIS run are added or replaced; tables of
    `base_ccm` for workbooks not read now are kept as they were."""
    out = dict(ccm) if isinstance(ccm, dict) else {}
    rows = {r.get("id"): r for r in (getattr(rendered, "manifest", None) or []) if isinstance(r, dict)}
    order: list[str] = []
    by_id: dict[str, dict] = {}
    for t in tables_of(base_ccm):
        by_id[t["table_id"]] = copy.deepcopy(t)
        order.append(t["table_id"])

    report = {"added": [], "updated": [], "refreshed": [], "kept": []}
    read_now: set[str] = set()
    for rf in getattr(rendered, "files", None) or []:
        if getattr(rf, "kind", "") != "sheet":
            continue
        row = rows.get(getattr(rf, "sel_id", "")) or {}
        rel = row.get("rel_path") or getattr(rf, "sel_id", "") or rf.name
        tid = table_id_for(rel)
        try:
            md = rf.path.read_text(encoding="utf-8")
        except OSError:
            continue
        entry = {
            "table_id": tid, "kind": "spreadsheet",
            "name": row.get("source") or rf.name, "rel_path": rel, "rendered": rf.name,
            "doc_id": None,
            "src_hash": row.get("src_hash"), "prepared_at": row.get("prepared_at"),
            "uploaded_at": row.get("uploaded_at"), "attached_at": _now(),
            "md": md, "grid": _read_grid(rf), "authored_by": "app",
        }
        old = by_id.get(tid)
        if old is None:
            report["added"].append(entry["name"])
            order.append(tid)
        elif old.get("md") != md:
            report["updated"].append(entry["name"])
        else:
            report["refreshed"].append(entry["name"])
        by_id[tid] = entry
        read_now.add(tid)
    report["kept"] = [by_id[t]["name"] for t in order if t not in read_now]

    out[TABLES_KEY] = [by_id[t] for t in order]
    link_documents(out)
    return out, report


# ------------------------------------------------------------------- saving ---
def canonical_on_save(incoming: dict, references: Iterable[Optional[dict]]) -> dict:
    """The tables a saved picture may carry. The browser round-trips the whole
    picture, so it could in principle send back an altered table. A table is the
    source's own data: what is kept is the app's stored version, by id, and a
    table that is not in any stored picture is dropped. Removing one (sending
    fewer) is the person's choice and is honoured."""
    out = dict(incoming) if isinstance(incoming, dict) else {}
    known: dict[str, dict] = {}
    for ref in references:
        for t in tables_of(ref):
            known.setdefault(t["table_id"], t)
    keep = []
    for t in tables_of(incoming):
        src = known.get(t["table_id"])
        if src is not None:
            keep.append(copy.deepcopy(src))
    if keep or TABLES_KEY in out:
        out[TABLES_KEY] = keep
    link_documents(out)
    return out


# -------------------------------------------------------------------- state ---
def state_of(ccm: dict, manifest: Optional[dict]) -> dict:
    """Per table: "current", "updated" (the workbook in the case is a newer
    version than the one attached) or "removed" (no longer in the case). A hint
    for the person; nothing is changed by it."""
    rows = {}
    if isinstance(manifest, dict):
        for r in manifest.get("items") or []:
            if isinstance(r, dict) and r.get("ok"):
                rows[r.get("id")] = r
    out = {}
    for t in tables_of(ccm):
        r = rows.get(t.get("rel_path"))
        if r is None:
            out[t["table_id"]] = {"state": "removed"}
            continue
        a, b = t.get("src_hash"), r.get("src_hash")
        changed = (a != b) if (a and b) else ((t.get("prepared_at") or "") != (r.get("prepared_at") or ""))
        out[t["table_id"]] = ({"state": "updated", "prepared_at": r.get("prepared_at")}
                              if changed else {"state": "current"})
    return out


# ------------------------------------------------------------- for the model ---
def _param_line(items: list[dict]) -> str:
    shown = items[:PARAM_LIST_CAP]
    parts = [f"{i['label']} [{i['owner']}] ({i['param_id']})" if i["owner"]
             else f"{i['label']} ({i['param_id']})" for i in shown]
    more = len(items) - len(shown)
    return "; ".join(parts) + (f"; …and {more} more" if more > 0 else "")


def _block_for(ccm: dict, t: dict) -> str:
    params = linked_params(ccm, t)
    head = f'----- TABLE {t["table_id"]} — workbook "{t.get("name") or t.get("rendered")}"'
    if t.get("doc_id"):
        head += f' (document {t["doc_id"]})'
    head += " -----"
    if params:
        line = (f"Parameters in the picture taken from this workbook ({len(params)}): "
                + _param_line(params))
    else:
        line = ("The picture holds no parameter traced to this workbook; the table is attached "
                "so its content is not lost.")
    return "\n".join([head, line, "The full table follows, cell for cell.", "", t.get("md") or ""])


def budget(ccm: dict, limit: Optional[int] = None) -> dict:
    """→ {"limit", "total", "included": [ids], "omitted": [{table_id,name,tokens}]}.
    In attach order; a table that would pass the limit is omitted whole."""
    limit = BUDGET_TOKENS if limit is None else limit
    used = 0
    included, omitted = [], []
    total = 0
    for t in tables_of(ccm):
        tok = _est_tokens(_block_for(ccm, t))
        total += tok
        if used + tok <= limit:
            used += tok
            included.append(t["table_id"])
        else:
            omitted.append({"table_id": t["table_id"], "name": t.get("name") or "", "tokens": tok})
    return {"limit": limit, "total": total, "included": included, "omitted": omitted}


def for_prompt(ccm: dict, limit: Optional[int] = None) -> tuple[dict, str]:
    """→ (the CCM as it should be dumped for a model, the attached-tables text).
    Without tables the first is the CCM unchanged and the second is ""."""
    ts = tables_of(ccm)
    if not ts:
        base = {k: v for k, v in ccm.items() if k != TABLES_KEY}
        return base, ""
    b = budget(ccm, limit)
    inc = set(b["included"])
    om = {o["table_id"] for o in b["omitted"]}
    slim = {k: v for k, v in ccm.items() if k != TABLES_KEY}
    slim[TABLES_KEY] = [{
        "table_id": t["table_id"],
        "workbook": t.get("name"),
        "from_document": t.get("doc_id"),
        "parameters": [p["param_id"] for p in linked_params(ccm, t)][:PARAM_LIST_CAP * 4],
        "full_table": ("attached after the CCM" if t["table_id"] in inc
                       else "NOT INCLUDED — over the size limit; ask the paraplanner"),
    } for t in ts]

    blocks = [_block_for(ccm, t) for t in ts if t["table_id"] in inc]
    lines = [
        "===== ATTACHED TABLES — the full spreadsheets behind the picture =====",
        "These are the complete workbooks that some parameters above were read from. "
        "They are the source's own data, the same standing as any document the picture "
        "was built from. A parameter lists its workbook through its provenance; the "
        "table gives what the parameters do not carry (for example the year-by-year "
        "figures behind a projection). Use them as source data: cite the sheet and "
        "cell, never recompute a figure the table already states.",
        "",
    ]
    lines.extend("\n\n".join(blocks).split("\n") if blocks else [])
    if om:
        names = ", ".join(o["name"] or o["table_id"] for o in b["omitted"])
        lines += ["", f"(Not included because of size: {names}.)"]
    lines.append("===== END ATTACHED TABLES =====")
    return slim, "\n".join(lines)


def dump_with_tables(ccm: dict, indent: int) -> tuple[str, str]:
    """→ (JSON text of the CCM with the slim table index, the tables block)."""
    base, block = for_prompt(ccm)
    return json.dumps(base, ensure_ascii=False, indent=indent), block
