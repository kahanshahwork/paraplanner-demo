#!/usr/bin/env python3
"""promote.py - make one Worker match another, safely.

You try a change on the DEMO Worker, and when it is right you bring the client
Worker (LIVE) to the same state. This is the "apply the same change to clients"
step, done as a comparison first and a copy second.

    python promote.py --from demo --to live            show the differences, change nothing
    python promote.py --from demo --to live --apply    copy them (asks you to type LIVE)
    python promote.py --from live --to demo --apply    the other way: refresh the demo from live

WHAT IT COMPARES, AND WHAT IT COPIES
    models      which model runs each of the four tasks, and its reasoning effort
    providers   which OpenRouter endpoints may serve each model (the pins)
    rates       the prices the firm is billed
    kits        the three knowledge kits, by checksum
    release     the app version installs are told to upgrade to, and its notes
    worker      which worker.js build is deployed (compared, never copied)

By default --apply copies models, providers, rates and kits. It does NOT copy
`release` unless you ask (--only release, or --all): publishing a release tells
every client install a new version exists, and that should happen after the
installer file has actually reached them, not as a side effect of a settings sync.

Kits are never read back from a Worker. The files in this repo are the source of
truth: a kit is promoted by publishing it from them, and only when the SOURCE
Worker already holds exactly what those files assemble to. If it does not, the
tool stops and tells you to publish to the source first - so what you promote is
always what you tested.

NEVER COPIED, ON PURPOSE: licences, machines, usage, firm keys. Those belong to
one Worker. A demo licence existing only on the demo Worker is the isolation.

Targets (names -> address and secret) come from ParaIQ-targets.json; see
targets.py. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Callable

import targets
import publish_kits

ITEMS = ["models", "providers", "rates", "kits", "release"]
DEFAULT_ITEMS = ["models", "providers", "rates", "kits"]


def _canon(x) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"))


# --------------------------------------------------------------------------- #
# Reading a Worker
# --------------------------------------------------------------------------- #

def read_state(t: targets.Target) -> dict:
    """Everything comparable about one Worker."""
    models_reply = targets.admin_call(t, "GET", "/admin/models")
    status = targets.admin_call(t, "GET", "/admin/status")
    kits = {}
    for name, meta in (status.get("kits") or {}).items():
        kits[name] = (meta or {}).get("sha256") if (meta or {}).get("published", True) else None
    release = models_reply.get("release") or {}
    return {
        "models": models_reply.get("models") or {},
        "providers": targets.admin_call(t, "GET", "/admin/model-providers").get("providers") or {},
        "rates": targets.admin_call(t, "GET", "/admin/rates").get("rates") or {},
        "kits": kits,
        "release": {"app_version": release.get("app_version") or "",
                    "notes": release.get("notes") or ""},
        "worker": status.get("worker_build") or "",
    }


# --------------------------------------------------------------------------- #
# Describing a difference
# --------------------------------------------------------------------------- #

def describe_dict_diff(src: dict, dst: dict) -> list[str]:
    lines = []
    for k in sorted(set(src) | set(dst)):
        a, b = src.get(k), dst.get(k)
        if _canon(a) == _canon(b):
            continue
        if k not in dst:
            lines.append(f"    + {k}: {_short(a)}   (only on source)")
        elif k not in src:
            lines.append(f"    - {k}: {_short(b)}   (only on target; would be removed)")
        else:
            lines.append(f"    ~ {k}: {_short(b)}  ->  {_short(a)}")
    return lines


def _short(x) -> str:
    s = _canon(x)
    return s if len(s) <= 90 else s[:87] + "..."


def compare(src: dict, dst: dict, local_kits: dict) -> dict:
    """item -> {"same": bool, "lines": [...], "note": str}"""
    out = {}
    for item in ("models", "providers", "rates"):
        same = _canon(src[item]) == _canon(dst[item])
        out[item] = {"same": same, "lines": [] if same else
                     describe_dict_diff(src[item], dst[item]), "note": ""}

    lines, same = [], True
    for name in sorted(local_kits):
        s, d, loc = src["kits"].get(name), dst["kits"].get(name), local_kits[name]
        if s != d:
            same = False
            lines.append(f"    ~ {name}: target {_h(d)} -> source {_h(s)}")
        if s != loc:
            lines.append(f"    ! {name}: source holds {_h(s)} but your kit files assemble "
                         f"to {_h(loc)}")
    stale = any(src["kits"].get(n) != local_kits[n] for n in local_kits)
    out["kits"] = {"same": same, "lines": lines, "stale": stale,
                   "note": "both hold kits older than your kit files" if (stale and same) else ""}

    rs, rd = src["release"], dst["release"]
    same = _canon(rs) == _canon(rd)
    out["release"] = {"same": same, "lines": [] if same else
                      [f"    ~ version: {rd['app_version'] or '(none)'} -> {rs['app_version'] or '(none)'}",
                       f"    ~ notes:   {_short(rd['notes'])} -> {_short(rs['notes'])}"],
                      "note": ""}

    ws, wd = src["worker"], dst["worker"]
    if ws == wd:
        out["worker"] = {"same": True, "lines": [], "note": ws or "no build marker on either"}
    else:
        out["worker"] = {"same": False, "note": "",
                         "lines": [f"    source: {ws or '(older than the build marker)'}",
                                   f"    target: {wd or '(older than the build marker)'}",
                                   "    worker.js is pasted by hand; paste the newer file into the older Worker."]}
    return out


def _h(sha) -> str:
    return (sha or "none")[:10]


# --------------------------------------------------------------------------- #
# Applying
# --------------------------------------------------------------------------- #

def apply_item(item: str, src: dict, dst_t: targets.Target, local_kits: dict,
               log: Callable[[str], None]) -> bool:
    """Copy one item onto the target. Returns True if it wrote something."""
    if item == "models":
        if not src["models"]:
            log("  models: the source has none set, so there is nothing to copy; skipped")
            return False
        targets.admin_call(dst_t, "POST", "/admin/models", {"models": src["models"]})
    elif item == "providers":
        targets.admin_call(dst_t, "POST", "/admin/model-providers", {"providers": src["providers"]})
    elif item == "rates":
        targets.admin_call(dst_t, "POST", "/admin/rates", {"rates": src["rates"]})
    elif item == "release":
        if not src["release"]["app_version"]:
            log("  release: the source has no release set; skipped")
            return False
        targets.admin_call(dst_t, "POST", "/admin/release", src["release"])
    elif item == "kits":
        for name in sorted(local_kits):
            publish_kits.publish_one(name, dst_t.url, dst_t.secret)
    log(f"  {item}: copied")
    return True


def run(args, out: Callable[[str], None] = print, ask=input) -> int:
    try:
        ts = targets.load_targets()
        for n in (args.src, args.dst):
            if n not in ts:
                raise targets.TargetError(f"No target named '{n}'. Known: {', '.join(sorted(ts))}.")
        if args.src == args.dst:
            raise targets.TargetError("--from and --to are the same Worker.")
        src_t, dst_t = ts[args.src], ts[args.dst]

        items = ITEMS if args.all else (
            [i.strip() for i in args.only.split(",") if i.strip()] if args.only else DEFAULT_ITEMS)
        bad = [i for i in items if i not in ITEMS]
        if bad:
            raise targets.TargetError(f"Unknown item(s): {', '.join(bad)}. Choose from {', '.join(ITEMS)}.")

        src, dst = read_state(src_t), read_state(dst_t)
        local_kits = publish_kits.local_digests()
    except targets.TargetError as exc:
        out(str(exc))
        return 2

    result = compare(src, dst, local_kits)
    out(f"\nSource  {src_t.name}  {src_t.url}")
    out(f"Target  {dst_t.name}  {dst_t.url}\n")
    different = []
    for item in ITEMS + ["worker"]:
        r = result[item]
        mark = "same     " if r["same"] else "DIFFERENT"
        picked = "" if item == "worker" else ("" if item in items else "  (not selected)")
        out(f"  {mark}  {item}{picked}" + (f"   {r['note']}" if r["note"] and r["same"] else ""))
        for line in r["lines"]:
            out(line)
        if not r["same"] and item in items:
            if item == "models" and not src["models"]:
                # The Worker refuses an empty table, and wiping a working
                # assignment to match an unset one is never what was meant.
                out("    (the source has none set, so there is nothing to copy)")
                continue
            different.append(item)

    if "kits" in items and not result["kits"]["same"] and result["kits"]["stale"]:
        out("\nSTOP: the source Worker does not hold what your kit files assemble to.\n"
            "Kits are promoted from your files, and only when the source already holds\n"
            "exactly them, so that what reaches the target is what was tested. Either:\n"
            f"  - publish your files to the source first:   python publish_kits.py --target {src_t.name}\n"
            f"  - or just put your current files on the target:   python publish_kits.py --target {dst_t.name}\n"
            "  - or leave kits out of this run:   add  --only models,providers,rates")
        return 3

    if not different:
        out("\nNothing to change for the selected items.")
        return 0
    if not args.apply:
        out(f"\nDry run - nothing was changed. To copy {', '.join(different)} onto "
            f"'{dst_t.name}', run again with --apply.")
        return 0

    if not targets.confirm_protected(
            dst_t, f"About to copy {', '.join(different)} from '{src_t.name}'.",
            args.yes, ask):
        out("Stopped. Nothing was changed.")
        return 1

    out("")
    for item in different:
        apply_item(item, src, dst_t, local_kits, out)

    # Read it back. A copy that cannot be seen to have worked has not worked.
    after = compare(src, read_state(dst_t), local_kits)
    still = [i for i in different if not after[i]["same"]]
    if still:
        out(f"\nWARNING: after copying, {', '.join(still)} still differ on '{dst_t.name}'.")
        for i in still:
            for line in after[i]["lines"]:
                out(line)
        return 4
    out(f"\nDone. '{dst_t.name}' now matches '{src_t.name}' for: {', '.join(different)}.")
    if any(i in different for i in ("models", "providers", "rates")):
        out("Installs on that Worker pick the settings up at their next check-in (about a minute).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Compare two Workers and (with --apply) make the target match the source.")
    ap.add_argument("--from", dest="src", required=True, metavar="NAME", help="the Worker to copy FROM")
    ap.add_argument("--to", dest="dst", required=True, metavar="NAME", help="the Worker to change")
    ap.add_argument("--apply", action="store_true", help="actually copy; without it, only show differences")
    ap.add_argument("--only", metavar="LIST",
                    help="comma list from: " + ", ".join(ITEMS) + f" (default: {','.join(DEFAULT_ITEMS)})")
    ap.add_argument("--all", action="store_true", help="every item, including release")
    ap.add_argument("--yes", action="store_true", help="skip the typed confirmation for a protected target")
    return run(ap.parse_args())


if __name__ == "__main__":
    sys.exit(main())
