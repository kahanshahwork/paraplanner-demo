"""
Backups, and every destructive action in the product.

WHY DELETES LIVE HERE AND NOT BESIDE THEIR RESOURCES
Putting delete_client next to create_client reads more naturally right up until
somebody adds a second delete path that forgets to take a backup. Gathering
them means the backup-then-delete order is structural rather than a convention
each new endpoint has to remember.

WHO CAN DO WHAT
  Backups   — anyone signed in, for their own team. Making a copy is safe, and
              a member who wants one before a big edit should not need to ask.
  Deletes   — the firm owner only, as instructed. A team admin manages people
              and work; removing a client's record is a different kind of act.
  Restores  — the owner only. A restore writes over the live tree.

TEAM ISOLATION
Every path is built from the team on the SESSION, never from the request. A
backup_id belonging to another team resolves to a file that does not exist, so
there is nothing to guard against.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from typing import Optional

from app.routers.auth import current_user, require_owner
from app.services import auth as auth_service
from app.services import backup as backup_service
from app.services.backup import BackupError
from app.storage import db
from app.storage.repositories import CaseRepo, ClientRepo
from app.core.config import DEFAULT_FIRM

log = logging.getLogger("paraplanner.backup")

backup_router = APIRouter(prefix="/api", tags=["backup"])


def _team_of(user, requested: Optional[str] = None) -> str:
    """The team whose data this request may touch — from the SESSION, never the URL.

    Deliberately identical to routers/api.py: a MEMBER always gets their own
    team and the `requested` value is ignored outright, which is what stops a
    crafted request reaching another team's backups. Only an owner, who belongs
    to no team, may name one.

    Two versions of this rule would be worse than one in the wrong place — the
    day they drift is the day one endpoint enforces isolation and another does
    not.
    """
    if not user.is_owner:
        return user.team_id
    team = requested or auth_service.resolve_team(user)
    if not team:
        raise HTTPException(400, "no teams exist yet — create one first")
    return team


# --------------------------------------------------------------------------- #
# Backups
# --------------------------------------------------------------------------- #

@backup_router.get("/backups")
def list_backups(team: Optional[str] = None, user=Depends(current_user)):
    """This team's backups, newest first."""
    team_id = _team_of(user, team)
    return {"team_id": team_id, "backups": backup_service.list_backups(team_id)}


@backup_router.post("/backups/case/{client_id}/{case_id}")
def backup_case(client_id: str, case_id: str, team: Optional[str] = None,
                user=Depends(current_user)):
    team_id = _team_of(user, team)
    case = CaseRepo(team_id).get(client_id, case_id)
    if not case:
        raise HTTPException(404, "case not found")
    client = ClientRepo(team_id).get(client_id)
    label = f"{client.display_name if client else client_id} — {case.name}"
    try:
        return backup_service.backup_case(
            team_id, client_id, case_id, label,
            taken_by=user.user_id, taken_by_name=user.display_name)
    except BackupError as exc:
        raise HTTPException(500, str(exc)) from exc


@backup_router.post("/backups/client/{client_id}")
def backup_client(client_id: str, team: Optional[str] = None,
                  user=Depends(current_user)):
    team_id = _team_of(user, team)
    client = ClientRepo(team_id).get(client_id)
    if not client:
        raise HTTPException(404, "client not found")
    try:
        return backup_service.backup_client(
            team_id, client_id, client.display_name,
            taken_by=user.user_id, taken_by_name=user.display_name)
    except BackupError as exc:
        raise HTTPException(500, str(exc)) from exc


@backup_router.post("/backups/team")
def backup_team(team: Optional[str] = None, user=Depends(current_user)):
    """Everything this team owns. Can be large — every document included."""
    team_id = _team_of(user, team)
    row = next((t for t in auth_service.list_teams()
                if t["team_id"] == team_id), None)
    try:
        return backup_service.backup_team(
            team_id, (row or {}).get("name", team_id),
            taken_by=user.user_id, taken_by_name=user.display_name)
    except BackupError as exc:
        raise HTTPException(500, str(exc)) from exc


@backup_router.get("/backups/{backup_id}/download")
def download_backup(backup_id: str, team: Optional[str] = None,
                    user=Depends(current_user)):
    """Hand the archive over, so a copy can live somewhere this machine is not."""
    team_id = _team_of(user, team)
    try:
        path = backup_service.get_archive(team_id, backup_id)
    except BackupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type="application/zip",
                        filename=f"{backup_id}.zip")


@backup_router.post("/backups/{backup_id}/restore")
def restore_backup(backup_id: str, team: Optional[str] = None,
                   user=Depends(require_owner)):
    team_id = _team_of(user, team)
    try:
        return backup_service.restore(team_id, backup_id)
    except BackupError as exc:
        # 409, not 500: "it already exists" is a legitimate answer to a valid
        # request, and telling the caller it was a server fault would send them
        # looking in the wrong place.
        raise HTTPException(409, str(exc)) from exc


@backup_router.delete("/backups/{backup_id}")
def remove_backup(backup_id: str, team: Optional[str] = None,
                  user=Depends(require_owner)):
    """Delete a backup. Owner only — this is the copy of last resort."""
    team_id = _team_of(user, team)
    if not backup_service.delete_backup(team_id, backup_id):
        raise HTTPException(404, "that backup does not exist")
    return {"ok": True, "deleted": backup_id}


# --------------------------------------------------------------------------- #
# Deletes — owner only, and never without a backup first
# --------------------------------------------------------------------------- #

def _confirm(expected: str, given: Optional[str]) -> None:
    """The name has to be typed. Not a nicety.

    A confirmation dialog is clicked through by reflex; a name has to be read
    off the screen and typed, which requires looking at WHICH record is about to
    go. The one time that matters is the one time it is the wrong client.
    """
    if (given or "").strip() != expected.strip():
        raise HTTPException(
            400, f"type the name exactly to confirm: '{expected}'")


@backup_router.delete("/clients/{client_id}/cases/{case_id}")
def delete_case(client_id: str, case_id: str, confirm: str = Query(""),
                team: Optional[str] = None, user=Depends(require_owner)):
    """Delete one case. A backup is written first, always."""
    team_id = _team_of(user, team)
    case = CaseRepo(team_id).get(client_id, case_id)
    if not case:
        raise HTTPException(404, "case not found")
    _confirm(case.name, confirm)

    client = ClientRepo(team_id).get(client_id)
    label = f"{client.display_name if client else client_id} — {case.name}"
    try:
        manifest = backup_service.backup_case(
            team_id, client_id, case_id, label, taken_by=user.user_id,
            taken_by_name=user.display_name, reason="before-delete")
    except BackupError as exc:
        # THE DELETE DOES NOT PROCEED. If the copy could not be written then
        # deleting is simply destroying, and the caller asked for neither.
        raise HTTPException(
            500, f"nothing was deleted — the backup failed first: {exc}") from exc

    CaseRepo(team_id).delete(client_id, case_id)
    log.info("case %s deleted by %s (backup %s)", case_id, user.user_id,
             manifest["backup_id"])
    return {"ok": True, "deleted": case.name, "backup": manifest}


@backup_router.delete("/clients/{client_id}")
def delete_client(client_id: str, confirm: str = Query(""),
                  team: Optional[str] = None, user=Depends(require_owner)):
    """Delete a client and every case beneath it. One backup covers the lot."""
    team_id = _team_of(user, team)
    client = ClientRepo(team_id).get(client_id)
    if not client:
        raise HTTPException(404, "client not found")
    _confirm(client.display_name, confirm)

    cases = CaseRepo(team_id).list(client_id)
    try:
        manifest = backup_service.backup_client(
            team_id, client_id, client.display_name, taken_by=user.user_id,
            taken_by_name=user.display_name, reason="before-delete")
    except BackupError as exc:
        raise HTTPException(
            500, f"nothing was deleted — the backup failed first: {exc}") from exc

    ClientRepo(team_id).delete(client_id)
    log.info("client %s and %s case(s) deleted by %s (backup %s)",
             client_id, len(cases), user.user_id, manifest["backup_id"])
    return {"ok": True, "deleted": client.display_name,
            "cases_removed": len(cases), "backup": manifest}


@backup_router.delete("/teams/{team_id}")
def delete_team(team_id: str, confirm: str = Query(""),
                user=Depends(require_owner)):
    """Delete a team, its clients and its cases.

    REFUSES WHILE ANYONE IS STILL IN IT. Removing a team under its members
    leaves accounts pointing at a team that no longer exists, and the failure
    surfaces later as an empty screen nobody can explain. Move them first.
    """
    row = next((t for t in auth_service.list_teams()
                if t["team_id"] == team_id), None)
    if not row:
        raise HTTPException(404, "team not found")
    _confirm(row["name"], confirm)

    members = [u for u in auth_service.list_users(user)
               if u.get("team_id") == team_id]
    if members:
        names = ", ".join(m.get("display_name") or m.get("username", "?")
                          for m in members[:5])
        raise HTTPException(
            409, f"{len(members)} member(s) are still in this team ({names}). "
                 f"Move or remove them first.")

    try:
        manifest = backup_service.backup_team(
            team_id, row["name"], taken_by=user.user_id,
            taken_by_name=user.display_name, reason="before-delete")
    except BackupError as exc:
        raise HTTPException(
            500, f"nothing was deleted — the backup failed first: {exc}") from exc

    from app.storage import paths, disk
    disk.delete_tree(paths.team_dir(DEFAULT_FIRM, team_id))
    with db.tx() as cx:
        cx.execute("DELETE FROM teams WHERE team_id = ?", (team_id,))
    log.info("team %s deleted by %s (backup %s)", team_id, user.user_id,
             manifest["backup_id"])
    return {"ok": True, "deleted": row["name"], "backup": manifest}


@backup_router.delete("/users/{user_id}")
def delete_user(user_id: str, confirm: str = Query(""),
                user=Depends(require_owner)):
    """Remove a member's account. Their team's work is untouched."""
    if user_id == user.user_id:
        # An owner deleting themselves leaves an installation with client data
        # and nobody who can reach the settings.
        raise HTTPException(400, "you cannot delete your own account")

    target = auth_service.get_user(user_id)
    if not target:
        raise HTTPException(404, "user not found")
    name = target.display_name or target.username
    _confirm(name, confirm)

    team_id = target.team_id or auth_service.resolve_team(user)
    manifest = None
    if team_id:
        try:
            manifest = backup_service.backup_user(
                team_id, {"user_id": target.user_id, "username": target.username,
                          "display_name": target.display_name,
                          "role": target.role, "team_id": target.team_id},
                name, taken_by=user.user_id, taken_by_name=user.display_name,
                reason="before-delete")
        except BackupError as exc:
            raise HTTPException(
                500, f"nothing was deleted — the backup failed first: {exc}"
            ) from exc

    with db.tx() as cx:
        # Sessions go too. Leaving them would keep a deleted account signed in
        # until its cookie happened to expire.
        cx.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        cx.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
    log.info("user %s deleted by %s", user_id, user.user_id)
    return {"ok": True, "deleted": name, "backup": manifest}
