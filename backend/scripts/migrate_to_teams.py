#!/usr/bin/env python3
"""
One-time migration to teams. Run once, on an install that predates them.

WHAT IT DOES
  1. Creates the control database if it is not there.
  2. Creates one team — "Default" — and puts every existing advisor in it.
  3. Moves advisors.json into the advisors table.
  4. Moves clients/ and chats/ under teams/{default}/.

WHY A DEFAULT TEAM RATHER THAN ASKING
Every existing advisor has no team, and an advisor with no team owns clients no
session can ever reach — which looks exactly like the app having eaten the
data. One team keeps everything visible from the first login; splitting into
real teams afterwards is a rename and a reassignment in the UI, done with eyes
on the screen rather than guessed at by a script.

SAFETY
  * Refuses to run twice.
  * Dry run by default. Nothing moves until --apply.
  * Copies then verifies then removes, so an interruption leaves the originals.
  * A NEW install never runs this. It has no advisors.json and no clients, and
    creates its own team the first time somebody makes one.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import DEFAULT_FIRM              # noqa: E402
from app.core.settings import DATA_ROOT               # noqa: E402
from app.services import auth                         # noqa: E402
from app.storage import db                            # noqa: E402

FIRM_DIR = DATA_ROOT / DEFAULT_FIRM
DEFAULT_TEAM_NAME = "Default"


def plan() -> dict:
    legacy_advisors = FIRM_DIR / "advisors.json"
    legacy_clients = FIRM_DIR / "clients"
    legacy_chats = FIRM_DIR / "chats"

    advisors = []
    if legacy_advisors.is_file():
        try:
            advisors = json.loads(legacy_advisors.read_text(encoding="utf-8"))
        except Exception as exc:                     # noqa: BLE001
            raise SystemExit(f"cannot read {legacy_advisors}: {exc}")

    clients = sorted(p.name for p in legacy_clients.iterdir()
                     if p.is_dir()) if legacy_clients.is_dir() else []
    chats = sorted(p.name for p in legacy_chats.iterdir()
                   if p.is_file()) if legacy_chats.is_dir() else []
    return {"advisors": advisors, "clients": clients, "chats": chats,
            "advisors_file": legacy_advisors,
            "clients_dir": legacy_clients, "chats_dir": legacy_chats}


def already_done() -> bool:
    return (FIRM_DIR / "teams").is_dir() and any((FIRM_DIR / "teams").iterdir())


def move_tree(src: Path, dst: Path) -> None:
    """Copy, verify, then remove. An interruption leaves the original intact."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, dirs_exist_ok=True)
    src_count = sum(1 for _ in src.rglob("*") if _.is_file())
    dst_count = sum(1 for _ in dst.rglob("*") if _.is_file())
    if src_count != dst_count:
        raise SystemExit(
            f"copy check failed for {src}: {src_count} files in, {dst_count} out. "
            f"Nothing has been deleted — investigate before retrying."
        )
    shutil.rmtree(src)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true",
                    help="actually do it (default is a dry run)")
    args = ap.parse_args()

    print(f"Data root : {DATA_ROOT}")
    print(f"Firm      : {DEFAULT_FIRM}\n")

    if not FIRM_DIR.is_dir():
        print("Nothing to migrate — this looks like a fresh install.")
        return
    if already_done():
        print("Already migrated: a teams/ folder is present. Nothing to do.")
        return

    p = plan()
    print(f"  advisors to import : {len(p['advisors'])}")
    for a in p["advisors"]:
        print(f"      {a.get('name', '?').strip() or '(unnamed)'}")
    print(f"  client folders     : {len(p['clients'])}")
    print(f"  chat files         : {len(p['chats'])}")
    print(f"\n  all of it goes into one team: \"{DEFAULT_TEAM_NAME}\"")

    if not args.apply:
        print("\nDry run. Nothing changed. Re-run with --apply to do it.")
        return

    db.init_db()
    team = auth.create_team(DEFAULT_TEAM_NAME)
    team_id = team["team_id"]
    print(f"\ncreated team {team_id}")

    for a in p["advisors"]:
        rec = auth.create_advisor(name=a.get("name", "").strip() or "Unnamed",
                                  email=a.get("email", ""), team_id=team_id)
        # Keep the ORIGINAL advisor_id. Every client meta.json points at it, and
        # a new id would orphan every client that advisor owns.
        with db.tx() as c:
            c.execute("UPDATE advisors SET advisor_id = ? WHERE advisor_id = ?",
                      (a["advisor_id"], rec["advisor_id"]))
        print(f"  imported advisor {a['advisor_id']}")

    team_root = FIRM_DIR / "teams" / team_id
    if p["clients_dir"].is_dir():
        move_tree(p["clients_dir"], team_root / "clients")
        print(f"  moved {len(p['clients'])} client folder(s)")
    if p["chats_dir"].is_dir():
        move_tree(p["chats_dir"], team_root / "chats")
        print(f"  moved {len(p['chats'])} chat file(s)")
    if p["advisors_file"].is_file():
        p["advisors_file"].rename(p["advisors_file"].with_suffix(".json.migrated"))
        print("  advisors.json kept as advisors.json.migrated")

    print(f"\nDone. Everything is in team \"{DEFAULT_TEAM_NAME}\" ({team_id}).")
    print("Start the app and create the first owner account when it asks.")


if __name__ == "__main__":
    main()
