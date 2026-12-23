"""Findings that rest on a figure or rule not yet matched to its official text.

The compliance resource marks every dated rule. Such a rule is never shown as settled and never
makes a finding mandatory by itself: the finding becomes one to confirm, with the official
place to look. The marks are read from the text that ran, so a rule matched in a later version
drops out without an app change."""
from __future__ import annotations

import json
import re
from pathlib import Path

_SOURCES = Path(__file__).with_name("law_sources.json")
_RECORD = re.compile(r'"id":\s*"((?:DR|CO)-[A-Z]+-\d+)"(.*?)(?="id":\s*"(?:DR|CO|PR)-|\Z)', re.S)


def _field(body: str, name: str) -> str:
    m = re.search(rf'"{name}":\s*"((?:[^"\\]|\\.)*)"', body)
    return m.group(1) if m else ""


def unsettled(text: str) -> dict[str, dict]:
    """id -> {title, places} for every rule or requirement in the text that needs confirming."""
    try:
        places = json.loads(_SOURCES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        places = {}
    out = {}
    for rid, body in _RECORD.findall(text or ""):
        if rid.startswith("DR-"):
            mark = _field(body, "mark")
            if not mark or mark.startswith(("PRIMARY-MATCHED", "PRIMARY-READ (full)")):
                continue
            title = _field(body, "topic")
        else:
            if _field(body, "status") != "SOURCED_PARTLY":
                continue
            title = _field(body, "title")
        ids = re.findall(r'\bA\d+\b', " ".join(re.findall(r'"source_ids":\s*\[([^\]]*)\]', body)
                                              + re.findall(r'"source_id":\s*"(A\d+)"', body)))
        out[rid] = {"id": rid, "title": title, "places": list(dict.fromkeys(places[i] for i in ids if i in places))[:3]}
    return out


def apply(result: dict, text: str, to_fix: tuple) -> dict:
    """Mark the findings in place. A finding to fix that rests on nothing else becomes one to confirm."""
    held = unsettled(text)
    ledger = result.get("ledger") if isinstance(result, dict) else None
    for e in ledger if isinstance(ledger, list) else []:
        if not isinstance(e, dict):
            continue
        used = [r.get("rule_id") if isinstance(r, dict) else r for r in e.get("rules_used") or []]
        used = [str(r) for r in used if r]
        own = str(e.get("obligation_id") or "")
        flagged = [r for r in used if r in held]
        if own in held:
            flagged.append(own)
        if not flagged:
            continue
        e["confirm"] = [held[r] for r in dict.fromkeys(flagged)]
        alone = own in held or (used and all(r in held for r in used))
        if alone and e.get("status") in to_fix:
            e["status"] = "adviser_to_confirm"
    return result
