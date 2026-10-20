#!/usr/bin/env python3
"""
traces — read the per-turn trace files from the command line.

Every turn writes 1_prompt.md, 2_reasoning.md, 3_output.md and meta.json. This
just saves digging through timestamped folders to find and compare them.

    python tools/traces.py list                    every run, newest last
    python tools/traces.py list --case CASE_ID     one case only
    python tools/traces.py show 003                the run whose folder starts 003
    python tools/traces.py compare 002 003         two runs side by side
    python tools/traces.py loops                   runs whose reasoning repeats

`loops` exists because a repetition loop is invisible in the summary numbers —
it looks like a large, healthy reasoning count. It only shows up when you look
for a block of text that appears over and over, which is what this does.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.core.config import DATA_ROOT, DEFAULT_FIRM      # noqa: E402

ROOT = DATA_ROOT / DEFAULT_FIRM / "traces"


def _set_firm(firm):
    """Traces live under data/{firm}/, so a non-default firm needs naming."""
    global ROOT
    ROOT = DATA_ROOT / (firm or DEFAULT_FIRM) / "traces"


def _runs(case=None):
    if not ROOT.exists():
        return []
    out = []
    for meta in sorted(ROOT.glob("*/*/*/meta.json")):
        if case and meta.parent.parent.parent.name != case:
            continue
        try:
            out.append((meta.parent, json.loads(meta.read_text(encoding="utf-8"))))
        except Exception:      # noqa: BLE001
            continue
    return sorted(out, key=lambda r: r[1].get("written_at", ""))


def _fmt(n):
    return f"{n:,}" if isinstance(n, int) else str(n or "—")


def cmd_list(args):
    rows = _runs(args.case)
    if not rows:
        print(f"No traces yet under {ROOT}")
        return
    print(f"{'run':<22} {'outcome':<10} {'provider':<12} {'effort':<7} "
          f"{'in':>9} {'out':>8} {'think':>8} {'cached':>8} {'secs':>7}")
    print("-" * 100)
    for d, m in rows:
        print(f"{d.name:<22} {m.get('outcome', '?'):<10} "
              f"{(m.get('provider_name') or '—'):<12} "
              f"{(m.get('reasoning_effort') or '—'):<7} "
              f"{_fmt(m.get('tokens_in')):>9} {_fmt(m.get('tokens_out')):>8} "
              f"{_fmt(m.get('reasoning_tokens')):>8} "
              f"{_fmt(m.get('cached_tokens')):>8} "
              f"{str(m.get('elapsed_seconds') or '—'):>7}")


def _find(prefix):
    hits = [(d, m) for d, m in _runs() if d.name.startswith(prefix)]
    if not hits:
        sys.exit(f"No run starting {prefix!r}")
    return hits[-1]


def cmd_show(args):
    d, m = _find(args.run)
    print(f"=== {d} ===\n")
    print(json.dumps(m, indent=2))
    print(f"\nFiles:\n  {d/'1_prompt.md'}\n  {d/'2_reasoning.md'}\n  {d/'3_output.md'}")


def cmd_compare(args):
    (da, ma), (db, mb) = _find(args.a), _find(args.b)
    keys = ["outcome", "provider_name", "reasoning_effort", "finish_reason",
            "tokens_in", "tokens_out", "reasoning_tokens", "cached_tokens",
            "elapsed_seconds", "generation_id"]
    w = max(len(k) for k in keys) + 2
    print(f"{'':<{w}} {da.name:<24} {db.name}")
    print("-" * (w + 50))
    for k in keys:
        va, vb = _fmt(ma.get(k)), _fmt(mb.get(k))
        mark = "  " if va == vb else "* "      # * marks what actually differed
        print(f"{mark}{k:<{w-2}} {va:<24} {vb}")


def cmd_loops(args):
    """Flag runs whose reasoning contains a heavily repeated block."""
    window, threshold = 240, 4
    for d, m in _runs(args.case):
        f = d / "2_reasoning.md"
        if not f.exists():
            continue
        text = " ".join(f.read_text(encoding="utf-8").split())
        if len(text) < window * threshold:
            continue
        tail = text[-window:]
        n = text.count(tail)
        if n >= threshold:
            print(f"{d.name}: repeated block x{n} "
                  f"(~{m.get('reasoning_tokens') or len(text)//4:,} thinking tokens, "
                  f"{m.get('outcome')})")
            print(f"    {tail[:120]}…")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--firm", help="defaults to the configured firm")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("list"); a.add_argument("--case"); a.set_defaults(fn=cmd_list)
    a = sub.add_parser("show"); a.add_argument("run"); a.set_defaults(fn=cmd_show)
    a = sub.add_parser("compare"); a.add_argument("a"); a.add_argument("b")
    a.set_defaults(fn=cmd_compare)
    a = sub.add_parser("loops"); a.add_argument("--case"); a.set_defaults(fn=cmd_loops)

    args = p.parse_args()
    _set_firm(args.firm)
    args.fn(args)
