"""
Accounts, sessions, and the one rule that decides what anybody can see.

THE RULE
A user sees an object if the object's team is their team. Owners see everything.
That is the whole authorisation model, and it is deliberately small enough to
hold in your head — a rule nobody can state exactly is a rule that gets applied
inconsistently.

The team comes from the SESSION, never from the request. Nothing a browser sends
can name a team, so a hand-crafted request cannot reach another team's data by
asking for it. Combined with team-scoped paths on disk, that gives two
independent barriers rather than one.

PASSWORDS
Hashed with PBKDF2-HMAC-SHA256, from the standard library. Not the strongest
scheme available, but it is the strongest one that needs no compiled dependency
on a Windows machine in an advice office — and a scheme that ships beats a
better scheme that breaks the installer. Per-password salt, iteration count
stored alongside so it can be raised later without invalidating old hashes.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from app.storage import db

PBKDF2_ROUNDS = 260_000


# --------------------------------------------------------------------------- #
# Passwords
# --------------------------------------------------------------------------- #

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(salt_hex), int(rounds))
        # compare_digest, not ==. A plain comparison returns faster on an early
        # mismatch, which leaks how much of the hash was guessed correctly.
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:                               # noqa: BLE001
        return False


# --------------------------------------------------------------------------- #
# The authenticated user
# --------------------------------------------------------------------------- #

@dataclass
class User:
    user_id: str
    username: str
    display_name: str
    team_id: Optional[str]
    role: str
    status: str
    # Only meaningful for an owner, who belongs to no team and must be working
    # in one. Set on the session, never accepted from the browser.
    active_team_id: Optional[str] = None
    # True while the password is one somebody else set. The screen holds the
    # person at "choose your own password" until it is false.
    must_change: bool = False

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"

    @property
    def can_manage_team(self) -> bool:
        return self.role in ("owner", "team_admin")

    def may_see_team(self, team_id: Optional[str]) -> bool:
        """The rule, in one place. Owners see everything; everyone else sees
        their own team and nothing else."""
        if self.is_owner:
            return True
        return team_id is not None and team_id == self.team_id


def _row_to_user(row, active_team_id: Optional[str] = None) -> User:
    keys = row.keys()
    return User(user_id=row["user_id"], username=row["username"],
                display_name=row["display_name"], team_id=row["team_id"],
                role=row["role"], status=row["status"],
                active_team_id=active_team_id,
                must_change=bool(row["must_change"]) if "must_change" in keys else False)


# --------------------------------------------------------------------------- #
# Teams
# --------------------------------------------------------------------------- #

def create_team(name: str) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("a team needs a name")
    team_id = db.new_id("team")
    with db.tx() as c:
        c.execute("INSERT INTO teams (team_id, name, created_at) VALUES (?,?,?)",
                  (team_id, name, db.now_iso()))
    _tell_control_plane()
    return {"team_id": team_id, "name": name}


def _tell_control_plane() -> None:
    """Push the roster after anything that changes who is in this firm.

    Teams and users are the two things the control panel shows by name, and
    neither of them used to announce itself: the roster went out at startup and
    on a settings save, and nowhere else. Debounced inside telemetry, so adding
    a team and then four people into it costs one request rather than five.

    Swallows everything. Reporting is downstream of the account that was just
    created; it must never be able to undo it.
    """
    try:
        from app.services import telemetry
        telemetry.push_roster_soon()
    except Exception:                               # noqa: BLE001
        pass


def list_teams() -> list[dict]:
    rows = db.conn().execute(
        "SELECT t.team_id, t.name, t.created_at,"
        "  (SELECT COUNT(*) FROM users u WHERE u.team_id = t.team_id) AS members,"
        "  (SELECT COUNT(*) FROM advisors a WHERE a.team_id = t.team_id) AS advisors"
        " FROM teams t ORDER BY t.name"
    ).fetchall()
    return [dict(r) for r in rows]


def get_team(team_id: str) -> Optional[dict]:
    row = db.conn().execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
    return dict(row) if row else None


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #

def create_user(username: str, password: str, display_name: str,
                role: str, team_id: Optional[str]) -> User:
    username = username.strip()
    if not username:
        raise ValueError("a username is required")
    if len(password) < 8:
        raise ValueError("the password must be at least 8 characters")
    if role not in ("member", "team_admin", "owner"):
        raise ValueError(f"unknown role: {role}")
    if role != "owner" and not team_id:
        raise ValueError("everyone except an owner must belong to a team")

    # AN OWNER MAY NOW HOLD A TEAM, AND NORMALLY DOES.
    #
    # This used to read `if role == "owner": team_id = None`, and that single
    # line is the source of a family of bugs. An owner belonging to no team had
    # to be special-cased everywhere: resolve_team() invented one by picking
    # the oldest, telemetry had to null it back out again so their work did not
    # land on some adviser's total, and the usage page had to relabel a NULL
    # row as "Owner" so it did not read like corrupt data.
    #
    # The owner is a team of one. Saying so in the table means none of those
    # special cases are needed, and their usage is attributed the same way
    # everyone else's is.
    #
    # Cross-team visibility is unaffected: every check that grants an owner
    # sight of other teams reads user.role, never user.team_id.

    user_id = db.new_id("usr")
    try:
        with db.tx() as c:
            c.execute(
                "INSERT INTO users (user_id, username, display_name, password_hash,"
                " team_id, role, status, created_at) VALUES (?,?,?,?,?,?,'active',?)",
                (user_id, username, display_name or username,
                 hash_password(password), team_id, role, db.now_iso()))
    except Exception as exc:                        # noqa: BLE001
        if "UNIQUE" in str(exc):
            raise ValueError(f"the username '{username}' is already taken") from exc
        raise
    _tell_control_plane()
    return User(user_id=user_id, username=username, display_name=display_name or username,
                team_id=team_id, role=role, status="active")


def list_users(viewer: User) -> list[dict]:
    """Users the viewer is allowed to see — their own team, or all for an owner."""
    sql = ("SELECT u.user_id, u.username, u.display_name, u.role, u.status,"
           " u.team_id, t.name AS team_name, u.created_at, u.last_login_at"
           " FROM users u LEFT JOIN teams t ON t.team_id = u.team_id")
    if viewer.is_owner:
        rows = db.conn().execute(sql + " ORDER BY u.username").fetchall()
    else:
        rows = db.conn().execute(sql + " WHERE u.team_id = ? ORDER BY u.username",
                                 (viewer.team_id,)).fetchall()
    return [dict(r) for r in rows]


def set_user_status(user_id: str, status: str) -> None:
    with db.tx() as c:
        c.execute("UPDATE users SET status = ? WHERE user_id = ?", (status, user_id))
        if status == "disabled":
            # Kill their sessions in the same transaction. A disabled user whose
            # session stays valid is not disabled, and the gap would last until
            # the token expired a fortnight later.
            c.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def set_password(user_id: str, password: str, must_change: bool = False) -> None:
    """Set a password and end every open session of that person.

    `must_change` is True when somebody ELSE chose it (an owner or team admin
    resetting a colleague): it is a temporary password, so the person is held at
    "choose your own" after signing in. A person changing their own, or an owner
    choosing a new one after the supplier approved a reset, passes False.
    """
    if len(password) < 8:
        raise ValueError("the password must be at least 8 characters")
    with db.tx() as c:
        c.execute("UPDATE users SET password_hash = ?, must_change = ? WHERE user_id = ?",
                  (hash_password(password), 1 if must_change else 0, user_id))
        c.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def change_own_password(user_id: str, current: str, new: str,
                        keep_token: Optional[str] = None) -> None:
    """The person's own change: needs the password they have now.

    Keeps the session they are using (so choosing a new password after a reset
    does not sign them straight out again); every OTHER session of theirs ends.
    """
    row = db.conn().execute("SELECT password_hash FROM users WHERE user_id = ?",
                            (user_id,)).fetchone()
    if row is None or not verify_password(current, row["password_hash"]):
        raise ValueError("that is not your current password")
    if len(new) < 8:
        raise ValueError("the new password must be at least 8 characters")
    if new == current:
        raise ValueError("choose a password different from the one you have now")
    with db.tx() as c:
        c.execute("UPDATE users SET password_hash = ?, must_change = 0 WHERE user_id = ?",
                  (hash_password(new), user_id))
        c.execute("DELETE FROM sessions WHERE user_id = ? AND token != ?",
                  (user_id, keep_token or ""))


def list_owners() -> list[dict]:
    """The firm's active owner accounts, for the supplier-approved reset."""
    rows = db.conn().execute(
        "SELECT user_id, username, display_name FROM users"
        " WHERE role = 'owner' AND status = 'active' ORDER BY created_at").fetchall()
    return [dict(r) for r in rows]


def get_user(user_id: str) -> Optional[User]:
    row = db.conn().execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return _row_to_user(row) if row else None


# --------------------------------------------------------------------------- #
# Sessions
# --------------------------------------------------------------------------- #

def login(username: str, password: str) -> Optional[str]:
    """Return a session token, or None. Never says WHICH half was wrong."""
    row = db.conn().execute("SELECT * FROM users WHERE username = ?",
                            (username.strip(),)).fetchone()
    if row is None:
        # Hash anyway. Returning instantly for an unknown username tells an
        # attacker which names are real, which is half of a password attack.
        hash_password(password)
        return None
    if row["status"] != "active" or not verify_password(password, row["password_hash"]):
        return None

    token = secrets.token_urlsafe(32)
    with db.tx() as c:
        c.execute("INSERT INTO sessions (token, user_id, created_at, expires_at)"
                  " VALUES (?,?,?,?)",
                  (token, row["user_id"], db.now_iso(), db.session_expiry()))
        c.execute("UPDATE users SET last_login_at = ? WHERE user_id = ?",
                  (db.now_iso(), row["user_id"]))
    return token


def user_for_token(token: str) -> Optional[User]:
    if not token:
        return None
    row = db.conn().execute(
        "SELECT u.*, s.expires_at, s.active_team_id FROM sessions s"
        " JOIN users u ON u.user_id = s.user_id WHERE s.token = ?", (token,)).fetchone()
    if row is None:
        return None
    if datetime.fromisoformat(row["expires_at"]) < datetime.now(timezone.utc):
        logout(token)
        return None
    if row["status"] != "active":
        return None
    return _row_to_user(row, row["active_team_id"])


def set_active_team(token: str, team_id: Optional[str]) -> None:
    """Remember which team an owner is working in, for this session only.

    Per session rather than per user, so the same owner can have two browsers
    open on two teams — which is exactly what someone comparing them does.
    """
    with db.tx() as c:
        c.execute("UPDATE sessions SET active_team_id = ? WHERE token = ?",
                  (team_id, token))


def set_user_team(user_id: str, team_id: Optional[str]) -> None:
    """Move somebody into a team.

    Used at signup to put the new owner into the team created for them, and
    available for moving staff between teams later. Deliberately does not touch
    their role: which team you are in and what you may do are separate
    questions, and conflating them is how a team move quietly becomes a
    promotion.
    """
    with db.tx() as c:
        c.execute("UPDATE users SET team_id = ? WHERE user_id = ?",
                  (team_id, user_id))


def resolve_team(user: User) -> Optional[str]:
    """The team a request should work in, with no way to end up with none.

    Members get their own. An owner gets whatever they last chose, then their
    OWN team, and only then falls back to the firm's first team.

    That middle step is new and it matters: an owner used to have no team at
    all, so this function guessed — returning the oldest team in the firm, which
    on a firm with staff meant the owner's own clients and cases were filed
    under somebody else's team. Now the owner has a team of one and their work
    goes there.

    The oldest-team fallback stays for accounts created before this change,
    which genuinely do have no team of their own.
    """
    if not user.is_owner:
        return user.team_id
    if user.active_team_id:
        return user.active_team_id
    if user.team_id:
        return user.team_id
    return db.oldest_team()


def logout(token: str) -> None:
    with db.tx() as c:
        c.execute("DELETE FROM sessions WHERE token = ?", (token,))


def purge_expired_sessions() -> int:
    with db.tx() as c:
        cur = c.execute("DELETE FROM sessions WHERE expires_at < ?", (db.now_iso(),))
        return cur.rowcount


# --------------------------------------------------------------------------- #
# Advisors — the link that gives every client and case a team
# --------------------------------------------------------------------------- #

def create_advisor(name: str, email: str, team_id: str) -> dict:
    advisor_id = db.new_id("adv")
    with db.tx() as c:
        c.execute("INSERT INTO advisors (advisor_id, team_id, name, email, status,"
                  " created_at) VALUES (?,?,?,?,'active',?)",
                  (advisor_id, team_id, name, email or "", db.now_iso()))
    return {"advisor_id": advisor_id, "team_id": team_id, "name": name,
            "email": email or "", "status": "active"}


def list_advisors(viewer: User) -> list[dict]:
    """Advisors an account may see, each carrying the name of its team.

    An owner has always received every team's advisors here — that part was
    right. What was missing is WHICH team each one belongs to: team_id was on
    the row but the team's NAME was not, so the only way to show an owner a
    firm split by team was to fetch the teams separately and join them in the
    browser. Every screen that did not bother showed one undifferentiated list.
    """
    sql = ("SELECT a.*, t.name AS team_name FROM advisors a"
           " LEFT JOIN teams t ON t.team_id = a.team_id")
    if viewer.is_owner:
        rows = db.conn().execute(sql + " ORDER BY t.name, a.name").fetchall()
    else:
        rows = db.conn().execute(sql + " WHERE a.team_id = ? ORDER BY a.name",
                                 (viewer.team_id,)).fetchall()
    return [dict(r) for r in rows]


def get_advisor(advisor_id: str) -> Optional[dict]:
    row = db.conn().execute("SELECT * FROM advisors WHERE advisor_id = ?",
                            (advisor_id,)).fetchone()
    return dict(row) if row else None


def advisor_team(advisor_id: str) -> Optional[str]:
    row = db.conn().execute("SELECT team_id FROM advisors WHERE advisor_id = ?",
                            (advisor_id,)).fetchone()
    return row["team_id"] if row else None


def delete_advisor(advisor_id: str) -> bool:
    with db.tx() as c:
        return c.execute("DELETE FROM advisors WHERE advisor_id = ?",
                         (advisor_id,)).rowcount > 0
