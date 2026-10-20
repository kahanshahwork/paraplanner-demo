"""
Reset a forgotten password, on the machine that holds the data.

    python reset_password.py                     list the accounts
    python reset_password.py --user owner        set a new password
    python reset_password.py --user owner --make-owner

WHY THIS IS A LOCAL SCRIPT AND NOT A CONTROL-PANEL BUTTON

Passwords are stored as PBKDF2-SHA256 with a per-password salt. That is one
way: nobody can read them back, including whoever wrote the app. Showing a
password anywhere would mean storing it reversibly and sending it off the
machine — and for a firm holding client files under record-keeping obligations,
a supplier who can sign in as them and read every case is a liability, not a
convenience.

So recovery is a RESET, performed by somebody standing at the machine. Needing
file access to the data folder is the authorisation: anyone with that could
read the database anyway, so this grants no power they did not already have.
It cannot be reached over the network, and it leaves the data untouched — the
account keeps its id, so every chat, client and case it owns comes back with it.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys


def main() -> int:
    ap = argparse.ArgumentParser(description="Reset a ParaIQ password.")
    ap.add_argument("--user", help="username to reset")
    ap.add_argument("--password", help="new password (omit to be prompted)")
    ap.add_argument("--make-owner", action="store_true",
                    help="also restore this account to firm owner")
    ap.add_argument("--data-root", help="data folder, if not the default")
    args = ap.parse_args()

    # Set before importing anything: DATA_ROOT is resolved at import time, so a
    # later assignment would point at the wrong folder and silently reset an
    # account in a database nobody is using.
    if args.data_root:
        os.environ["PP_DATA_ROOT"] = args.data_root

    from app.core.settings import DATA_ROOT
    from app.services import auth
    from app.storage import db

    print(f"\nData folder: {DATA_ROOT}")
    if not (DATA_ROOT / "control.db").is_file():
        print("\nNo control.db here. If your data lives somewhere else, pass it:\n"
              r"    python reset_password.py --data-root C:\ppdata-dev" "\n")
        return 1

    db.init_db()
    rows = db.conn().execute(
        "SELECT user_id, username, display_name, role, status, team_id "
        "FROM users ORDER BY CASE role WHEN 'owner' THEN 0 ELSE 1 END, username"
    ).fetchall()

    if not rows:
        print("\nThere are no accounts in this database.\n")
        return 1

    print(f"\n{len(rows)} account(s):\n")
    for r in rows:
        print(f"  {r['username']:<20} {r['display_name'] or '':<24} "
              f"{r['role']:<12} {r['status']}")

    if not args.user:
        print("\nRe-run with --user <username> to set a new password.\n")
        return 0

    target = next((r for r in rows if r["username"] == args.user), None)
    if not target:
        print(f"\nNo account called '{args.user}'.\n")
        return 1

    password = args.password
    if not password:
        # getpass, so the new password is not left in the shell's history where
        # the next person to open a terminal can read it.
        password = getpass.getpass(f"\nNew password for {args.user}: ")
        again = getpass.getpass("Type it again: ")
        if password != again:
            print("\nThose did not match. Nothing was changed.\n")
            return 1

    if len(password) < 8:
        print("\nToo short — passwords must be at least 8 characters. "
              "Nothing was changed.\n")
        return 1

    with db.tx() as cx:
        cx.execute("UPDATE users SET password_hash = ?, status = 'active' "
                   "WHERE user_id = ?",
                   (auth.hash_password(password), target["user_id"]))
        if args.make_owner:
            cx.execute("UPDATE users SET role = 'owner' WHERE user_id = ?",
                       (target["user_id"],))
        # Every existing session for this account is ended. If the reason for
        # the reset was that somebody else had the password, leaving their
        # cookie working would defeat the whole exercise.
        cx.execute("DELETE FROM sessions WHERE user_id = ?", (target["user_id"],))

    print(f"\nPassword reset for '{args.user}'"
          + (" and restored to owner." if args.make_owner else ".")
          + "\nAny existing sign-ins for that account have been ended."
          + "\nEverything it owns — chats, clients, cases — is untouched.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
