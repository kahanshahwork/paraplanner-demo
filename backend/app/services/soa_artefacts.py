"""
soa_artefacts.py — persists the three artefacts and runs the checks the trace makes mechanical.

WHAT THE PERSON SEES

Nothing new in the chat pane. The document streams exactly as it always did. What this adds
is a second place to look: a Checks panel listing pass/fail lines with the kit version at the
top, each pointing at the section it concerns.

WHY THE CHECKS LIVE HERE AND NOT IN THE KIT

The kit already holds these checks — they are among its `[hard]` heuristics, and the model
runs them on itself. This is not a replacement for that and does not overrule it. It is the
same checks run a second time, deterministically, by something that cannot talk itself out
of a result. A model asked whether it served every goal will answer honestly and can still
be wrong about it; counting rows cannot.

Only checks that are genuinely mechanical live here. Nothing that needs judgement is
attempted: no check below has an opinion about whether the advice is good, only about
whether the document is internally complete.

WHAT A MISSING TRACE MEANS

That the checks could not run — not that the document failed. The distinction matters and is
reported as `not_run` rather than as a failure, because conflating the two teaches people to
ignore the panel.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class Check:
    id: str
    title: str
    status: str            # "pass" | "fail" | "not_run"
    detail: str = ""
    locations: list | None = None

    def dict(self) -> dict:
        d = asdict(self)
        if d["locations"] is None:
            d.pop("locations")
        return d


# ---------------------------------------------------------------- the checks --
def _goals_served(trace: dict) -> Check:
    rows = trace.get("goal_coverage") or []
    if not rows:
        return Check("goals_served", "Every goal served or scoped out", "not_run",
                     "the trace records no goal coverage")
    blank = [r for r in rows
             if not (r.get("served_by") or r.get("scoped_out") or r.get("or_scoped_out"))]
    if blank:
        names = [r.get("goal_ref") or r.get("goal") or "?" for r in blank]
        return Check("goals_served", "Every goal served or scoped out", "fail",
                     f"{len(blank)} of {len(rows)} goals have neither a recommendation nor a "
                     f"scope-out basis", names)
    return Check("goals_served", "Every goal served or scoped out", "pass",
                 f"all {len(rows)} goals accounted for")


def _no_orphan_recommendation(trace: dict) -> Check:
    recs = trace.get("recommendations") or []
    if not recs:
        return Check("orphan_rec", "No recommendation serves nothing", "not_run",
                     "the trace records no recommendations")
    orphans = [r.get("ref", "?") for r in recs if not r.get("serves_goals")]
    if orphans:
        return Check("orphan_rec", "No recommendation serves nothing", "fail",
                     f"{len(orphans)} recommendation(s) name no goal", orphans)
    return Check("orphan_rec", "No recommendation serves nothing", "pass",
                 f"all {len(recs)} recommendations trace to a goal")


def _figures_traced(trace: dict) -> Check:
    figs = trace.get("figures") or []
    if not figs:
        return Check("figures_traced", "Every figure traces to a source", "not_run",
                     "the trace records no figures")
    untraced = [f.get("ref", "?") for f in figs if not f.get("source")]
    if untraced:
        return Check("figures_traced", "Every figure traces to a source", "fail",
                     f"{len(untraced)} figure(s) carry no source", untraced)
    return Check("figures_traced", "Every figure traces to a source", "pass",
                 f"all {len(figs)} figures traced")


def _unknown_not_narrated(trace: dict) -> Check:
    figs = trace.get("figures") or []
    recs = trace.get("recommendations") or []
    unresolved = [f for f in figs if f.get("resolved") is False]
    if not unresolved:
        return Check("unknown_gated", "Unresolved figures have a gated claim", "pass",
                     "no unresolved figures")
    gated = " ".join(json.dumps(r.get("gated_claims") or []) for r in recs)
    ungated = [f.get("ref", "?") for f in unresolved if (f.get("ref") or "\0") not in gated]
    if ungated:
        return Check("unknown_gated", "Unresolved figures have a gated claim", "fail",
                     f"{len(ungated)} unresolved figure(s) with no claim held back", ungated)
    return Check("unknown_gated", "Unresolved figures have a gated claim", "pass",
                 f"all {len(unresolved)} unresolved figures gated")


def _open_items_surfaced(trace: dict) -> Check:
    items = trace.get("open_items") or []
    if not items:
        return Check("open_surfaced", "Open items reach the adviser", "pass",
                     "no open items")
    missing = [i.get("ref", "?") for i in items if not i.get("in_issue_summary")]
    if missing:
        return Check("open_surfaced", "Open items reach the adviser", "fail",
                     f"{len(missing)} open item(s) not marked as surfaced", missing)
    return Check("open_surfaced", "Open items reach the adviser", "pass",
                 f"all {len(items)} open items surfaced")


def _conditional_sections(trace: dict) -> Check:
    secs = trace.get("sections") or []
    if not secs:
        return Check("sections_accounted", "Every heading accounted for", "not_run",
                     "the trace records no sections")
    silent = [s.get("heading", "?") for s in secs
              if s.get("written") is False and not (s.get("omitted_because") or s.get("basis"))]
    if silent:
        return Check("sections_accounted", "Every heading accounted for", "fail",
                     f"{len(silent)} heading(s) omitted with no reason recorded", silent)
    return Check("sections_accounted", "Every heading accounted for", "pass",
                 f"all {len(secs)} headings accounted for")


# --- these two need no trace at all; they read the client document directly ---
_MACHINERY = re.compile(r"\b(PN-[A-Z0-9\-]+|SEC-[A-Z0-9\-]+|CALC-[A-Z0-9\-]+|R-\d{3})\b")
_THIRD_PARTY = re.compile(r"\b(the adviser|your adviser|the advisor|your advisor)\b", re.I)


def _no_machinery(document: str) -> Check:
    hits = sorted(set(_MACHINERY.findall(document)))
    if hits:
        return Check("no_machinery", "No internal identifiers on the client's page", "fail",
                     f"{len(hits)} identifier(s) reached the document", hits)
    return Check("no_machinery", "No internal identifiers on the client's page", "pass")


def _firm_speaks_as_itself(document: str) -> Check:
    hits = sorted({m.lower() for m in _THIRD_PARTY.findall(document)})
    if hits:
        return Check("firm_voice", "The firm speaks as itself", "fail",
                     "the document refers to the adviser in the third person", hits)
    return Check("firm_voice", "The firm speaks as itself", "pass")


def run_checks(artefacts: dict) -> dict:
    """Deterministic checks over one generation. Never raises."""
    document = artefacts.get("document") or ""
    trace = artefacts.get("trace")

    checks = [_no_machinery(document), _firm_speaks_as_itself(document)]

    if not trace:
        reason = ("no trace was emitted" if not artefacts.get("separated")
                  else "the trace could not be parsed")
        for cid, title in (
            ("goals_served", "Every goal served or scoped out"),
            ("orphan_rec", "No recommendation serves nothing"),
            ("figures_traced", "Every figure traces to a source"),
            ("unknown_gated", "Unresolved figures have a gated claim"),
            ("open_surfaced", "Open items reach the adviser"),
            ("sections_accounted", "Every heading accounted for"),
        ):
            checks.append(Check(cid, title, "not_run", reason))
    else:
        checks += [_goals_served(trace), _no_orphan_recommendation(trace),
                   _figures_traced(trace), _unknown_not_narrated(trace),
                   _open_items_surfaced(trace), _conditional_sections(trace)]

    counts = {"pass": 0, "fail": 0, "not_run": 0}
    for c in checks:
        counts[c.status] += 1
    return {
        "checks": [c.dict() for c in checks],
        "counts": counts,
        # "not_run" is NOT a failure. A generation with no trace is a generation whose
        # mechanical checks could not run; saying otherwise trains people to ignore the panel.
        "overall": "fail" if counts["fail"] else ("partial" if counts["not_run"] else "pass"),
    }


# ------------------------------------------------------------- persistence ---
def save(base_dir: Path, turn_id: str, artefacts: dict, res_stamp: dict) -> dict:
    """Write the three artefacts plus the check report beside the case.

    The kit stamp is recorded by the PLATFORM, from the files it actually loaded — never
    asked of the model. A model will produce a plausible version string whether or not it
    is right, and a wrong stamp makes every later comparison untrustworthy.
    """
    out = base_dir / "soa" / turn_id
    out.mkdir(parents=True, exist_ok=True)

    (out / "soa.md").write_text(artefacts.get("document") or "", encoding="utf-8")
    (out / "issues.md").write_text(artefacts.get("issues") or "", encoding="utf-8")
    if artefacts.get("trace_raw"):
        (out / "trace.json").write_text(artefacts["trace_raw"], encoding="utf-8")

    report = run_checks(artefacts)
    meta = {
        "turn_id": turn_id,
        "at": datetime.now(timezone.utc).isoformat(),
        "resource": res_stamp,
        "separated": artefacts.get("separated", False),
        "trace_parsed": artefacts.get("trace_parsed", False),
        "checks": report,
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    return meta
