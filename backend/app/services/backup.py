"""
Backups. Taken on demand by anyone, and taken automatically before any delete.

THE RULE THIS MODULE EXISTS TO ENFORCE: nothing that holds client data is
destroyed without a copy being written first. A firm's cases carry the
documents a client supplied, the picture built from them, the review, and the
advice record — material an advice business is obliged to keep. A delete button
without this is a one-click way to lose records that cannot be recreated.

WHERE THEY GO
  <data root>/<firm>/_backups/<team_id>/<backup_id>.zip   the archive
  <data root>/<firm>/_backups/<team_id>/<backup_id>.json  a sidecar manifest

Separate from teams/ so live data and backups never interleave, and inside the
data root so they survive an app update and travel with the firm's own backup
of that folder.

TEAM ISOLATION IS THE PATH, NOT A CHECK
Every function takes a team and builds a path underneath it. A caller cannot
reach another team's backups by passing a different id, because the id only
selects a file inside the team directory their session already resolved. This
is the same reasoning as storage/paths.py: a forgotten permission check is a
leak, a path that cannot be constructed is not.

THE MANIFEST IS A SIDECAR, ON PURPOSE
Listing backups reads the .json files, never the archives. Opening thirty zips
to draw one page would be slow on a spinning disk and pointless on any.
"""
from __future__ import annotations

import logging
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.core.config import DEFAULT_FIRM
from app.storage import paths, disk

log = logging.getLogger("paraplanner.backup")

KINDS = ("case", "client", "team", "user")


class BackupError(Exception):
    """Something went wrong writing or reading a backup."""


def _stamp() -> str:
    """Sortable, filename-safe, and readable at a glance.

    Sortable matters: the list is drawn newest-first, and sorting on the id
    means never parsing a date to order a page.
    """
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _slug(text: str, limit: int = 40) -> str:
    """A readable fragment of the name, for a filename.

    Client names go into these. Only characters that are safe on Windows
    survive, and the ORIGINAL name is kept in the manifest — the filename is a
    convenience, never the record.
    """
    safe = "".join(c if (c.isalnum() or c in "-_") else "-" for c in (text or ""))
    while "--" in safe:
        safe = safe.replace("--", "-")
    return safe.strip("-")[:limit] or "unnamed"


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# Creating
# --------------------------------------------------------------------------- #

def create(kind: str, team: str, *, label: str, source_dir: Optional[Path] = None,
           records: Optional[dict] = None, taken_by: str = "",
           taken_by_name: str = "", reason: str = "manual",
           firm: str = DEFAULT_FIRM) -> dict:
    """Write one backup and return its manifest.

    `source_dir` is zipped whole when given — that is the case, client or team
    directory. `records` carries anything held in the database rather than on
    disk, which is how a user is backed up at all: a member has no folder, only
    a row.

    Raises BackupError rather than returning a failure flag. Every caller here
    is about to delete something, and a backup that quietly did not happen is
    the one outcome this module must never produce.
    """
    if kind not in KINDS:
        raise BackupError(f"unknown backup kind '{kind}'")

    # UNIQUE, NOT MERELY TIMESTAMPED. The id was kind_label_timestamp at
    # one-second resolution, so backing up the same case twice inside a second
    # produced the same filename and the second copy silently overwrote the
    # first. That is easy to do — take a backup, then delete the thing, which
    # takes another — and it means this module destroying a backup, which is the
    # single outcome it exists to prevent.
    #
    # A counter rather than a random suffix: the ids stay readable and sort in
    # the order the backups were taken, which is what the list depends on.
    base = f"{kind}_{_slug(label)}_{_stamp()}"
    backup_id = base
    suffix = 2
    while paths.backup_archive(firm, team, backup_id).exists() or \
            paths.backup_manifest(firm, team, backup_id).exists():
        backup_id = f"{base}-{suffix}"
        suffix += 1

    archive = paths.backup_archive(firm, team, backup_id)
    archive.parent.mkdir(parents=True, exist_ok=True)

    manifest = {
        "backup_id": backup_id,
        "kind": kind,
        "label": label,                  # the real name, unslugged
        "team_id": team,
        "taken_at": _iso(),
        "taken_by": taken_by,
        "taken_by_name": taken_by_name,
        # "manual" or "before-delete". A firm looking at this list needs to know
        # which copies exist because someone chose to make one, and which exist
        # because something was removed.
        "reason": reason,
        "files": 0,
        "bytes": 0,
        "has_records": bool(records),
    }

    try:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            if source_dir and source_dir.is_dir():
                for item in sorted(source_dir.rglob("*")):
                    if not item.is_file():
                        continue
                    z.write(item, str(Path("data") / item.relative_to(source_dir)))
                    manifest["files"] += 1
                    manifest["bytes"] += item.stat().st_size
            if records:
                import json
                z.writestr("records.json", json.dumps(records, indent=2))
            # A copy inside the archive as well as beside it. The sidecar makes
            # listing fast; the embedded copy means an archive copied off to a
            # USB stick still explains itself.
            import json as _json
            z.writestr("manifest.json", _json.dumps(manifest, indent=2))
    except Exception as exc:                        # noqa: BLE001
        # A half-written zip is worse than none: it looks like a backup and
        # restores nothing.
        archive.unlink(missing_ok=True)
        raise BackupError(f"could not write the backup: {exc}") from exc

    manifest["archive_bytes"] = archive.stat().st_size
    disk.write_json(paths.backup_manifest(firm, team, backup_id), manifest)
    log.info("backup %s written (%s files, reason=%s)",
             backup_id, manifest["files"], reason)
    return manifest


def backup_case(team: str, client_id: str, case_id: str, label: str,
                taken_by: str = "", taken_by_name: str = "",
                reason: str = "manual", firm: str = DEFAULT_FIRM) -> dict:
    return create("case", team, label=label,
                  source_dir=paths.case_dir(firm, team, client_id, case_id),
                  records={"client_id": client_id, "case_id": case_id},
                  taken_by=taken_by, taken_by_name=taken_by_name,
                  reason=reason, firm=firm)


def backup_client(team: str, client_id: str, label: str, taken_by: str = "",
                  taken_by_name: str = "", reason: str = "manual",
                  firm: str = DEFAULT_FIRM) -> dict:
    """A client and every case beneath it — the client directory holds both."""
    return create("client", team, label=label,
                  source_dir=paths.client_dir(firm, team, client_id),
                  records={"client_id": client_id},
                  taken_by=taken_by, taken_by_name=taken_by_name,
                  reason=reason, firm=firm)


def backup_team(team: str, label: str, taken_by: str = "",
                taken_by_name: str = "", reason: str = "manual",
                firm: str = DEFAULT_FIRM) -> dict:
    """Everything the team owns: every client, every case, every chat."""
    return create("team", team, label=label,
                  source_dir=paths.team_dir(firm, team),
                  taken_by=taken_by, taken_by_name=taken_by_name,
                  reason=reason, firm=firm)


def backup_user(team: str, user_row: dict, label: str, taken_by: str = "",
                taken_by_name: str = "", reason: str = "manual",
                firm: str = DEFAULT_FIRM) -> dict:
    """A member has no folder — only a database row, minus their password.

    The hash is deliberately dropped. Restoring an account should require a new
    password to be set, and a credential sitting in an archive that anyone with
    file access can open is a liability with no matching benefit.
    """
    safe = {k: v for k, v in (user_row or {}).items()
            if k not in ("password_hash", "hash", "salt")}
    return create("user", team, label=label, records={"user": safe},
                  taken_by=taken_by, taken_by_name=taken_by_name,
                  reason=reason, firm=firm)


# --------------------------------------------------------------------------- #
# Listing and reading
# --------------------------------------------------------------------------- #

def list_backups(team: str, firm: str = DEFAULT_FIRM) -> list[dict]:
    """This team's backups, newest first. Never another team's."""
    folder = paths.team_backups_dir(firm, team)
    if not folder.is_dir():
        return []
    out = []
    for meta_file in folder.glob("*.json"):
        meta = disk.read_json(meta_file)
        if not meta:
            continue
        archive = paths.backup_archive(firm, team, meta.get("backup_id", ""))
        # Reported rather than hidden. A manifest with no archive means someone
        # deleted the zip by hand, and a list that quietly omits it would let a
        # firm believe they hold a copy they do not.
        meta["available"] = archive.is_file()
        out.append(meta)
    return sorted(out, key=lambda m: m.get("taken_at", ""), reverse=True)


def get_archive(team: str, backup_id: str, firm: str = DEFAULT_FIRM) -> Path:
    """The archive's path, for download. The team segment comes from the caller's
    session, so a backup_id from another team simply does not exist here."""
    archive = paths.backup_archive(firm, team, backup_id)
    if not archive.is_file():
        raise BackupError("that backup does not exist")
    return archive


def delete_backup(team: str, backup_id: str, firm: str = DEFAULT_FIRM) -> bool:
    archive = paths.backup_archive(firm, team, backup_id)
    meta = paths.backup_manifest(firm, team, backup_id)
    found = archive.is_file() or meta.is_file()
    archive.unlink(missing_ok=True)
    meta.unlink(missing_ok=True)
    return found


# --------------------------------------------------------------------------- #
# Restoring
# --------------------------------------------------------------------------- #

def restore(team: str, backup_id: str, firm: str = DEFAULT_FIRM) -> dict:
    """Put a case or client backup back on disk.

    REFUSES TO OVERWRITE. If the target already exists the restore stops
    instead of merging, because a merge of two versions of a case produces a
    third that matches neither — and nobody could tell afterwards which values
    the adviser actually approved. Delete or rename the live one first, and
    that deletion takes its own backup.
    """
    meta = disk.read_json(paths.backup_manifest(firm, team, backup_id))
    if not meta:
        raise BackupError("that backup does not exist")
    archive = paths.backup_archive(firm, team, backup_id)
    if not archive.is_file():
        raise BackupError("the manifest exists but the archive file is missing")

    kind = meta.get("kind")
    records = {}
    with zipfile.ZipFile(archive) as z:
        if "records.json" in z.namelist():
            import json
            records = json.loads(z.read("records.json"))

        if kind == "case":
            target = paths.case_dir(firm, team, records["client_id"],
                                    records["case_id"])
        elif kind == "client":
            target = paths.client_dir(firm, team, records["client_id"])
        elif kind == "team":
            target = paths.team_dir(firm, team)
        else:
            raise BackupError(
                f"a '{kind}' backup cannot be restored automatically — it holds "
                f"a database record, not files. Recreate the account and set a "
                f"new password.")

        if target.exists() and any(target.iterdir()):
            raise BackupError(
                f"'{meta.get('label')}' already exists. Restoring would merge "
                f"two versions into one that matches neither. Delete the "
                f"current one first — that takes its own backup.")

        target.mkdir(parents=True, exist_ok=True)
        for name in z.namelist():
            if not name.startswith("data/") or name.endswith("/"):
                continue
            rel = Path(name[len("data/"):])
            # Absolute paths and .. segments in an archive are the classic zip
            # traversal; refuse rather than write outside the target.
            if rel.is_absolute() or ".." in rel.parts:
                raise BackupError(f"the archive contains an unsafe path: {name}")
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)

    log.info("backup %s restored to %s", backup_id, target)
    return {"ok": True, "restored": meta.get("label"), "kind": kind,
            "path": str(target)}
