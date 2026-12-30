"""
Extraction endpoints: upload documents, run the comprehension call, fetch the
result (with in/out tokens). Kept in its own router module (modular).

DOCUMENT SELECTION — WHICH PREPARED DOCUMENTS ACTUALLY GO TO THE MODEL

Preparing a case shows the adviser what every upload became. Selection is what
lets them act on it: tick the documents this run should read, leave the rest.
The ticks live in doc_selection.json next to the render manifest, and BOTH
extract paths filter against that file after rendering — the gate is enforced
here, not in the UI. It has to be: extract-stream is a GET consumed by the
browser's EventSource, which cannot carry a body, so a client-side choice would
have no way to reach the server at all.

Three states, and the difference between the last two is the whole point:

  no file          a case prepared before selection existed. Send everything —
                   its behaviour is exactly what it was, untouched.
  file, ids listed send those documents.
  file, empty      the adviser unticked everything. REFUSE and say so. Reading
                   this as "send it all" would turn a deliberate exclusion into
                   the opposite instruction, which is the one failure this
                   feature exists to prevent.
"""
from typing import Optional
from fastapi import Depends, APIRouter, UploadFile, File, HTTPException, Form, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from pathlib import Path
import os
import tempfile
import shutil

from app.routers.auth import current_user

def _team_of(user, requested: Optional[str] = None) -> str:
    """The team this request works in — from the SESSION, never the URL.

    A member always gets their own, whatever they ask for. That is what makes a
    crafted request unable to cross teams.

    An owner belongs to no team, so one is resolved for them: whatever they last
    chose in this session, or the firm's first team. It used to be an error
    unless they named one, which meant the person who owns the firm was locked
    out of every client and case the moment a second team existed — while
    advisors kept working, because that endpoint handles owners separately. A
    confusing half-broken app rather than a clear refusal.
    """
    from app.services import auth as _auth
    return _auth.team_for_request(user, requested)    # the one shared copy of the rule



from app.storage.repositories import ExtractionRepo, CaseRepo, CCMRepo
from app.storage import paths
from app.services import roa_case
from app.services.render_layer import render, upload_name_of, discard_prepared, LOOSE_GROUP
from app.services import upload_edit
from app.services import run_instruction
from app.services.extraction import run_extraction
from app.core.config import DEFAULT_EXTRACTION_MODEL, DEFAULT_FIRM
from app.services import task_models as _tm
from app.services import telemetry
from app.services import cancel
from app.services import activity   # the desktop pets: what is running, how it ended
import time as _time
from datetime import datetime, timezone


def _res_stamp(res: str) -> dict:
    """Which kit produced this record. Goes onto every artefact.

    "WHICH KIT WROTE THIS ADVICE" IS THE FIRST QUESTION IN A COMPLIANCE REVIEW.
    Kits can now change without an app redeploy, so the version has to be
    written onto the record at the moment it is produced — inferring it later is
    guesswork, and ASIC will not accept a guess.

    NEVER RAISES. A stamp is metadata about a run, and failing to read it must
    not be able to discard the run itself. An unavailable version is recorded as
    unknown, which is honest and still tells a reviewer that the record predates
    a working stamp rather than implying a version it cannot vouch for.
    """
    try:
        from app.services import res_client
        meta = res_client.res_meta(res)
        return {"resource": res,
                "res_version": meta.get("version"),
                "res_sha256": meta.get("sha256"),
                "res_source": meta.get("source")}
    except Exception as exc:                        # noqa: BLE001
        return {"resource": res, "res_version": None, "res_error": str(exc)[:200]}

extraction_router = APIRouter(prefix="/api", tags=["extraction"])

# erepo is built per request from the session's team — see _team_of.
# crepo is built per request from the session's team — see _team_of.

# One prepare per case at a time. Conversion is serialised on the COM thread
# anyway, but without this a second request would wipe the output directory out
# from under the first one mid-batch.
_PREPARING: set[tuple[str, str]] = set()
# ccmrepo is built per request from the session's team — see _team_of.

# Reading afresh would replace the copied picture with one built from the new documents alone.
FRESH_ON_LINKED = ("This case was made from an earlier one, so new documents are added to the "
                   "copied picture. Choose to add them.")
SELECTION_FILE = "doc_selection.json"
MANIFEST_FILE = "render_manifest.json"

NOTHING_SELECTED = (
    "No documents are selected for this case. Tick at least one prepared "
    "document before running extraction."
)


def _selection_path(team_id: str, client_id: str, case_id: str) -> Path:
    return paths.case_dir(DEFAULT_FIRM, team_id, client_id, case_id) / SELECTION_FILE


def _manifest_path(team_id: str, client_id: str, case_id: str) -> Path:
    return paths.case_dir(DEFAULT_FIRM, team_id, client_id, case_id) / MANIFEST_FILE


def _read_selection(team_id: str, client_id: str, case_id: str) -> list[str] | None:
    """The ticked ids, or None when this case has no selection at all.

    None is NOT the empty list. None means nothing was ever chosen (a legacy
    case) and everything ships; [] means everything was deliberately unticked
    and nothing ships.
    """
    from app.storage import disk
    data = disk.read_json(_selection_path(team_id, client_id, case_id))
    if not isinstance(data, dict) or not isinstance(data.get("selected"), list):
        return None
    return [str(i) for i in data["selected"]]


def _write_selection(team_id: str, client_id: str, case_id: str, selected: list[str]) -> None:
    from app.storage import disk
    from datetime import datetime, timezone
    disk.write_json(_selection_path(team_id, client_id, case_id), {
        "selected": selected,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })


def _selectable_ids(manifest: dict | None) -> list[str]:
    """Ids a manifest offers for selection, in manifest order. A row that was
    skipped (duplicate, unsupported) has nothing to send, so it is not one."""
    if not isinstance(manifest, dict):
        return []
    out = []
    for it in manifest.get("items", []):
        if it.get("ok") and it.get("id"):
            out.append(it["id"])
    return out


def _filter_rendered(rendered, selected: list[str]):
    """Keep only the rendered files the adviser ticked. Matching is by sel_id,
    the same id the manifest row carries, so a zip holding two files of the same
    name resolves correctly."""
    keep = set(selected)
    rendered.files = [f for f in rendered.files if f.sel_id in keep]
    return rendered


def _rendered_from_prepared(team_id: str, client_id: str, case_id: str, manifest: dict | None):
    """Rebuild a RenderResult from the files prepare already produced.

    Extraction used to render everything a second time, which meant the adviser
    approved one set of files and the model was handed another set produced
    moments later. Reading the prepared files closes that gap: what was
    previewed is what is sent.

    Returns None whenever the prepared set cannot be trusted — no directory (a
    case prepared before these were kept), or a manifest row whose file is
    missing. The caller then renders fresh, so a missing file degrades to the
    old behaviour instead of silently sending fewer documents than were ticked.
    """
    from app.services.render_layer import RenderResult, RenderedFile

    if not isinstance(manifest, dict):
        return None
    prepared = paths.case_prepared(DEFAULT_FIRM, team_id, client_id, case_id)
    if not prepared.is_dir():
        return None

    res = RenderResult(
        manifest=manifest.get("items", []),
        skipped=manifest.get("skipped", []),
        notes=manifest.get("notes", []),
        source_count=manifest.get("source_count", 0),
        archive_count=manifest.get("archive_count", 0),
    )
    for it in manifest.get("items", []):
        if not it.get("ok") or not it.get("rendered"):
            continue
        p = prepared / it["rendered"]
        companion = it.get("companion", "")
        if not p.exists() or (companion and not (prepared / companion).exists()):
            return None
        res.files.append(RenderedFile(
            name=it["rendered"], path=p, kind=it.get("kind", "text"),
            note=it.get("note", ""), origin=it.get("origin", ""),
            sel_id=it.get("id", ""), preview_name=it.get("preview", ""),
            companion=companion,
        ))
    return res if res.files else None


def _prepared_file(team_id: str, client_id: str, case_id: str, item_id: str) -> tuple[Path, dict]:
    """Resolve a manifest id to the file on disk, or raise.

    The id is looked up IN THE MANIFEST and the filename is read from the row
    found there — the client's string never becomes part of a path. Anything
    else would let a crafted id walk out of the case folder and read arbitrary
    files off the server.
    """
    from app.storage import disk
    manifest = disk.read_json(_manifest_path(team_id, client_id, case_id))
    if not isinstance(manifest, dict):
        raise HTTPException(404, "nothing prepared for this case")
    row = next((it for it in manifest.get("items", [])
                if it.get("id") == item_id and it.get("ok") and it.get("rendered")), None)
    if row is None:
        raise HTTPException(404, "no prepared document with that id")

    prepared = paths.case_prepared(DEFAULT_FIRM, team_id, client_id, case_id).resolve()
    target = (prepared / Path(row["rendered"]).name).resolve()
    if target.parent != prepared or not target.is_file():
        raise HTTPException(404, "prepared file is no longer on disk — re-prepare the case")
    return target, row


@extraction_router.post("/clients/{client_id}/cases/{case_id}/upload")
async def upload_files(client_id: str, case_id: str, files: list[UploadFile] = File(...),
                       user=Depends(current_user), team: Optional[str] = None):
    """Save raw uploads to the case's uploads dir. Accepts multiple files / zips.

    MISSED BY THE TEAMS MIGRATION. This route referenced `team_id` while taking
    no session, so the name resolved to nothing at all and every upload raised
    NameError -> 500. It was also unauthenticated, which is the more serious
    half: without current_user there was no session to take a team from, so
    there was nothing stopping an unsigned request writing into a case path.
    Same one-line pattern as the rest of this file — resolve once, at the top.
    """
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    up = ExtractionRepo(team_id).uploads_dir(client_id, case_id)

    # CHECKED BEFORE ANYTHING IS WRITTEN. A program or script is never part of a
    # client's file, and planting one on the host is the only thing it could be
    # for; every document, image, mail, sheet and archive type is accepted as
    # before. The browser's name is made safe for Windows (no folders, no device
    # names, no ":" that would write a hidden stream) -- an ordinary name is kept
    # exactly as it was.
    from app.core import security as _sec
    named = []
    for f in files:
        name = _sec.safe_filename(f.filename, fallback="upload")
        if Path(name).suffix.lower() in _sec.BLOCKED_UPLOAD_EXTENSIONS:
            raise HTTPException(400, f"“{name}” is a program or script, which a case never "
                                     "needs, so it was not uploaded. Nothing in this batch was saved.")
        named.append((f, name))

    saved, replaced = [], []
    for f, name in named:
        dest = up / name
        if dest.exists():
            replaced.append(dest.name)          # same name: the new copy takes its place
        # Copied in chunks with a running total, so a single file cannot fill the
        # disk. The cap (500 MB) is far above any real client document. Same speed
        # as before: one pass, 1 MB at a time.
        tmp = dest.with_name(dest.name + ".part")
        written = 0
        try:
            with open(tmp, "wb") as out:
                while True:
                    chunk = f.file.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > _sec.MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            413, f"“{name}” is larger than "
                                 f"{_sec.MAX_UPLOAD_BYTES // (1024 * 1024)} MB, so it was not "
                                 "uploaded. Files before it in this batch were saved.")
                    out.write(chunk)
            os.replace(tmp, dest)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        saved.append(dest.name)
    return {"uploaded": saved, "replaced": replaced}


@extraction_router.get("/clients/{client_id}/cases/{case_id}/uploads")
def list_uploads(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    up = paths.case_uploads(DEFAULT_FIRM, team_id, client_id, case_id)
    if not up.exists():
        return {"files": [], "details": []}
    from datetime import datetime, timezone
    files = sorted((p for p in up.iterdir() if p.is_file()), key=lambda p: p.name)
    return {"files": [p.name for p in files],
            # when each one reached the app, so the screen can say so
            "details": [{"name": p.name, "size": p.stat().st_size,
                         "uploaded_at": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat()}
                        for p in files]}


@extraction_router.delete("/clients/{client_id}/cases/{case_id}/uploads/{filename}")
def delete_upload(client_id: str, case_id: str, filename: str, user=Depends(current_user), team: Optional[str] = None):
    """Remove one uploaded file — and only the prepared documents that came from it.

    It used to discard the whole prepared set, so removing one file meant
    converting every other document again. The documents that came from other
    uploads are left exactly as they were."""
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    up = paths.case_uploads(DEFAULT_FIRM, team_id, client_id, case_id)
    # guard against path traversal — only operate on a bare filename in this dir
    name = Path(filename).name
    if not name or len(name.encode("utf-8")) > 255:
        raise HTTPException(404, "file not found")      # no such name can exist on disk
    target = up / name
    try:
        found = target.is_file()
    except OSError:
        found = False
    if not found:
        raise HTTPException(404, "file not found")
    if (client_id, case_id) in _PREPARING:
        raise HTTPException(409, "This case is being prepared — wait for it to finish or cancel it first.")
    target.unlink()
    if not any(p.is_file() for p in up.iterdir()):
        _clear_manifest(team_id, client_id, case_id)          # nothing left to describe
    else:
        _drop_rows(team_id, client_id, case_id, lambda row: upload_name_of(row) == target.name)
    return {"ok": True, "deleted": target.name}


@extraction_router.delete("/clients/{client_id}/cases/{case_id}/uploads")
def clear_uploads(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    """Remove ALL uploaded files for the case and clear the render manifest.
    Lets the advisor start the document set over."""
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    up = paths.case_uploads(DEFAULT_FIRM, team_id, client_id, case_id)
    removed = 0
    if up.exists():
        for p in up.iterdir():
            if p.is_file():
                p.unlink()
                removed += 1
    _clear_manifest(team_id, client_id, case_id)
    return {"ok": True, "removed": removed}


def _clear_manifest(team_id: str, client_id: str, case_id: str) -> None:
    """The manifest, the selection and the prepared files go together. A tick
    points at an id in a manifest, and a manifest row points at a rendered file;
    once the uploads change all three describe a file set that no longer exists."""
    mpath = _manifest_path(team_id, client_id, case_id)
    if mpath.exists():
        mpath.unlink()
    spath = _selection_path(team_id, client_id, case_id)
    if spath.exists():
        spath.unlink()
    _safe_rmtree(str(paths.case_prepared(DEFAULT_FIRM, team_id, client_id, case_id)))


def _recount(manifest: dict) -> dict:
    """Counts follow the rows — never kept separately, so they cannot drift."""
    items = manifest.get("items", [])
    manifest["source_count"] = len(items)
    manifest["rendered_count"] = sum(1 for it in items if it.get("ok") and it.get("rendered"))
    manifest["skipped"] = [f"{it.get('source', it.get('id'))} — {it.get('error')}" if it.get("outcome") == "failed"
                           else f"{it.get('source', it.get('id'))} (duplicate)"
                           for it in items if not it.get("ok")]
    manifest["archive_count"] = len({it.get("upload") for it in items
                                     if (it.get("group") or LOOSE_GROUP) != LOOSE_GROUP and it.get("upload")}) \
        if any("upload" in it for it in items) else manifest.get("archive_count", 0)
    manifest["selection_supported"] = bool(_selectable_ids(manifest))
    return manifest


def _drop_rows(team_id: str, client_id: str, case_id: str, pred) -> list[dict]:
    """Remove the manifest rows `pred` matches, with their prepared files and
    their ticks. Everything else stays exactly as it was. → the rows removed."""
    from app.storage import disk
    mpath = _manifest_path(team_id, client_id, case_id)
    manifest = disk.read_json(mpath)
    if not isinstance(manifest, dict):
        return []
    prepared = paths.case_prepared(DEFAULT_FIRM, team_id, client_id, case_id)
    gone = [it for it in manifest.get("items", []) if pred(it)]
    if not gone:
        return []
    for it in gone:
        discard_prepared(prepared, it)
    gone_ids = {it.get("id") for it in gone}
    manifest["items"] = [it for it in manifest.get("items", []) if it.get("id") not in gone_ids]
    _recount(manifest)
    prev = _read_selection(team_id, client_id, case_id)
    if prev is not None:
        _write_selection(team_id, client_id, case_id, [i for i in prev if i not in gone_ids])
    manifest["selected"] = _read_selection(team_id, client_id, case_id) or []
    disk.write_json(mpath, manifest)
    return gone


@extraction_router.delete("/clients/{client_id}/cases/{case_id}/prepared")
def delete_prepared(client_id: str, case_id: str, id: str, user=Depends(current_user),
                    team: Optional[str] = None):
    """Remove ONE prepared document from the app.

    The adviser's own original is somewhere else and is never touched; this only
    takes the app's copy away. That includes the app's stored copy of an
    uploaded archive: the document is taken out of it, so a later "redo all
    conversions" cannot bring it back. Removing means removing.

    The other documents are not re-converted, re-ticked or reordered."""
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    if (client_id, case_id) in _PREPARING:
        raise HTTPException(409, "This case is being prepared — wait for it to finish or cancel it first.")
    from app.storage import disk
    manifest = disk.read_json(_manifest_path(team_id, client_id, case_id))
    row = next((it for it in (manifest or {}).get("items", []) if it.get("id") == id), None)
    if row is None:
        raise HTTPException(404, "no prepared document with that id")

    up = paths.case_uploads(DEFAULT_FIRM, team_id, client_id, case_id)
    upload_name = upload_name_of(row)
    stored = up / Path(upload_name).name
    source_removed = False
    if stored.is_file():
        if (row.get("group") or LOOSE_GROUP) == LOOSE_GROUP:
            stored.unlink()                                  # a file uploaded on its own
            source_removed = True
        else:
            inner = str(row.get("rel_path") or id).split("/")[1:]
            try:
                source_removed = upload_edit.remove_member(stored, inner)
            except Exception:                                # noqa: BLE001
                source_removed = False
    # a loose file shares its id with its upload; an archive member does not
    _drop_rows(team_id, client_id, case_id, lambda it: it.get("id") == id)
    if not (up.exists() and any(p.is_file() for p in up.iterdir())):
        _clear_manifest(team_id, client_id, case_id)          # nothing left to describe
    m = disk.read_json(_manifest_path(team_id, client_id, case_id)) or {
        "source_count": 0, "items": [], "selection_supported": False, "selected": []}
    m["selected"] = _read_selection(team_id, client_id, case_id) or []
    return {"ok": True, "removed": row.get("source") or id, "source_removed": source_removed,
            "manifest": m}


def _safe_rmtree(path: str) -> None:
    """Delete a temp tree without ever raising. On Windows a file handle may
    linger briefly after a reader closes (antivirus, indexer, or a slow release),
    so we retry a few times, then give up silently — a leftover temp folder is
    harmless (the OS clears %TEMP%), whereas raising here would 500 the request."""
    import shutil as _sh
    import time as _t
    import stat as _stat

    def _on_error(func, p, exc_info):
        try:
            os.chmod(p, _stat.S_IWRITE)
            func(p)
        except Exception:
            pass

    for _ in range(5):
        try:
            _sh.rmtree(path, onerror=_on_error)
            return
        except Exception:
            _t.sleep(0.3)
    # final best-effort, swallow anything left
    _sh.rmtree(path, ignore_errors=True)


@extraction_router.post("/clients/{client_id}/cases/{case_id}/prepare")
def prepare(client_id: str, case_id: str, mode: str = "add", user=Depends(current_user), team: Optional[str] = None):
    """Render the uploaded files (no model call) and KEEP the output, returning a
    manifest: how many source files the zip(s) held, what each converted to
    (PDF / markdown / passthrough), and what junk/dupes were dropped.

    The rendered files are kept rather than thrown away, which is what lets the
    adviser open one and see what the model will be handed — a manifest row can
    say "summary.txt → PDF", but only the file itself answers WHICH summary it
    is. Extraction then reads these same files, so what was previewed is exactly
    what is sent, and nothing is rendered twice.
    """
    team_id = _team_of(user, team)
    if (client_id, case_id) in _PREPARING:
        raise HTTPException(409, "This case is already being prepared.")
    up, prepared, existing = _prepare_dirs(team_id, client_id, case_id, redo=(mode == "redo"))
    return _finish_prepare(team_id, client_id, case_id,
                           render(up, prepared, existing=existing), mode=mode)


def _prepare_dirs(team_id: str, client_id: str, case_id: str, redo: bool = False):
    """Validate the case; return (uploads, prepared, existing manifest).

    ADD (the default) keeps what is already prepared and hands the last manifest
    to the render layer, which converts only what is new, changed or failed.

    REDO wipes the previous output first and returns no manifest, so every
    document is converted again. Wiping is what makes that safe: leftovers from
    an earlier prepare still occupy output names, so the render layer's
    collision suffixing would push this run's files to summary__2.pdf against
    files that no longer belong.
    """
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    up = paths.case_uploads(DEFAULT_FIRM, team_id, client_id, case_id)
    if not up.exists() or not any(up.iterdir()):
        raise HTTPException(400, "no uploaded documents to prepare")
    prepared = paths.case_prepared(DEFAULT_FIRM, team_id, client_id, case_id)
    from app.storage import disk
    existing = None if redo else disk.read_json(_manifest_path(team_id, client_id, case_id))
    if redo:
        _safe_rmtree(str(prepared))
    prepared.mkdir(parents=True, exist_ok=True)
    return up, prepared, (existing if isinstance(existing, dict) else None)


def _finish_prepare(team_id: str, client_id: str, case_id: str, rendered, mode: str = "add") -> dict:
    """Build, reconcile and persist the manifest. Shared by both prepare paths."""
    manifest = {
        "source_count": rendered.source_count,
        "archive_count": rendered.archive_count,
        "rendered_count": len(rendered.files),
        "items": rendered.manifest,
        "skipped": rendered.skipped,
        "notes": rendered.notes,
    }

    # This manifest carries ids, so the UI can offer selection against it.
    manifest["selection_supported"] = True
    manifest["last_prepare"] = {
        "at": datetime.now(timezone.utc).isoformat(),
        "mode": "redo" if mode == "redo" else "add",
        "converted": getattr(rendered, "converted", 0),
        "kept": getattr(rendered, "kept", 0),
        "cancelled": bool(getattr(rendered, "cancelled", False)),
    }

    # Ticks survive a re-prepare where the document survives it. Anything newly
    # found stays unticked — a document the adviser has never seen is never sent
    # on their behalf.
    previous = _read_selection(team_id, client_id, case_id)
    valid = set(_selectable_ids(manifest))
    kept = [i for i in (previous or []) if i in valid]
    _write_selection(team_id, client_id, case_id, kept)
    manifest["selected"] = kept

    # persist alongside the case so it survives reload
    from app.storage import disk
    disk.write_json(_manifest_path(team_id, client_id, case_id), manifest)
    return manifest


@extraction_router.get("/clients/{client_id}/cases/{case_id}/prepare/stream")
def prepare_stream(client_id: str, case_id: str, request: Request, mode: str = "add", run_id: Optional[str] = None,
                   user=Depends(current_user), team: Optional[str] = None):
    """Prepare the documents, reporting each file as it is converted.

    A GET consumed by EventSource, and therefore a GET WITH SIDE EFFECTS — the
    request is the work. EventSource auto-reconnects when a response ends and
    re-issues the GET, which on this endpoint would silently start a second
    conversion of the whole pack. `retry` set to a day switches that off at the
    protocol level so it cannot happen however the client behaves, and the run
    is guarded per case so a reconnect that slips through attaches to nothing.

    Conversion happens on the COM worker thread; this generator only relays what
    that thread reports, so the queue drains at its own pace and the browser
    sees each document land.
    """
    team_id = _team_of(user, team)
    import json as _json
    import queue as _queue
    import threading as _threading

    key = (client_id, case_id)
    _here = activity.request_is_local(request)     # for the desktop pet
    # Busy is checked BEFORE anything is touched: it used to wipe the output
    # first, so a second request destroyed the first one's work and was then
    # told the case was busy.
    if key in _PREPARING:
        def busy():
            yield "retry: 86400000\n\n"
            yield f"data: {_json.dumps({'type': 'error', 'error': 'This case is already being prepared.'})}\n\n"
            yield f"data: {_json.dumps({'type': 'end'})}\n\n"
        return StreamingResponse(busy(), media_type="text/event-stream")

    up, prepared, existing = _prepare_dirs(team_id, client_id, case_id, redo=(mode == "redo"))

    def gen():
        yield "retry: 86400000\n\n"
        _PREPARING.add(key)
        token = cancel.begin(run_id, user.user_id, "Prepare")
        pet = activity.start(user.user_id, "Prepare", team_id=team_id, client_id=client_id,
                             case_id=case_id, local=_here)
        events: "_queue.Queue[dict | None]" = _queue.Queue()
        box = {}
        started = _time.time()
        _seen: dict = {}

        def work():
            try:
                box["result"] = render(up, prepared, on_event=events.put,
                                       existing=existing, cancel=token)
            except Exception as exc:              # noqa: BLE001
                box["error"] = str(exc)
            finally:
                events.put(None)                  # the only terminator

        worker = _threading.Thread(target=work, name="prepare", daemon=True)
        worker.start()
        try:
            while True:
                ev = events.get()
                if ev is None:
                    break
                yield f"data: {_json.dumps(ev)}\n\n"
            worker.join(timeout=30)
            if "error" in box:
                _seen.update(ok=False, error=box["error"])
                yield f"data: {_json.dumps({'type': 'error', 'error': box['error']})}\n\n"
            else:
                manifest = _finish_prepare(team_id, client_id, case_id, box["result"], mode=mode)
                _rows = list(getattr(box["result"], "manifest", None) or [])
                _failed = [r for r in _rows if r.get("outcome") == "failed"]
                _seen.update(ok=not _failed, docs=len(_rows),
                             error=(f"{len(_failed)} of {len(_rows)} document(s) did not convert: "
                                    + "; ".join(str(r.get("error") or "")[:120]
                                                for r in _failed[:3])) if _failed else None)
                yield f"data: {_json.dumps({'type': 'complete', 'manifest': manifest, 'cancelled': bool(box['result'].cancelled)})}\n\n"
        finally:
            _PREPARING.discard(key)
            cancel.end(run_id)
            _res = box.get("result")
            activity.finish(pet, "failed" if "error" in box else
                            "stopped" if (_res is None or getattr(_res, "cancelled", False)) else "done")
            # DOCUMENT CONVERSION IS THE MOST LIKELY THING TO FAIL ON A FIRM'S
            # MACHINE — it depends on their Office install, and the COM path has
            # never run outside a developer's Windows. It reported nothing, so a
            # firm whose PowerPoint conversion is broken looked identical to one
            # that never prepared a document. No tokens and no model here; what
            # matters is whether it worked and how long it took.
            telemetry.record(
                "prepare.run",
                team_id=team_id, user_id=user.user_id, role=user.role,
                ms=int((_time.time() - started) * 1000),
                ok=_seen.get("ok", False),
                error=_seen.get("error") if _seen else
                      "the stream ended before preparation finished",
                meta={"docs": _seen["docs"]} if "docs" in _seen else None,
            )
            yield f"data: {_json.dumps({'type': 'end'})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


@extraction_router.get("/clients/{client_id}/cases/{case_id}/prepare")
def get_prepared(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    from app.storage import disk
    m = disk.read_json(_manifest_path(team_id, client_id, case_id))
    if not m:
        return {"source_count": 0, "items": [], "selection_supported": False, "selected": []}
    # A manifest written before ids existed cannot be ticked against. Say so
    # plainly rather than rebuilding it — the case keeps working exactly as it
    # did, and re-preparing is the adviser's call, not ours.
    m["selection_supported"] = bool(_selectable_ids(m))
    m["selected"] = _read_selection(team_id, client_id, case_id) or []
    return m


class SelectionBody(BaseModel):
    selected: list[str]


@extraction_router.get("/clients/{client_id}/cases/{case_id}/preview")
def preview_prepared(client_id: str, case_id: str, id: str, user=Depends(current_user), team: Optional[str] = None):
    """Stream one prepared document — the rendered form, byte for byte what the
    model will be handed.

    This is what makes selection answerable. Two files named summary.txt from
    different folders in a zip are, by the render layer's own content hashing,
    guaranteed to differ (identical ones are collapsed into a single row). The
    manifest can say both were prepared; it cannot say which one holds 2024.
    Opening it can.
    """
    team_id = _team_of(user, team)
    from fastapi.responses import FileResponse
    import mimetypes

    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    target, row = _prepared_file(team_id, client_id, case_id, id)

    # Almost every prepared file is a PDF, served inline so the browser's own
    # viewer renders it in the panel. A kind="sheet" row's "rendered" file is
    # the Markdown text sent to the model (see sheet_grid.py) — the UI's own
    # table view is the primary way to look at it, but "Open in new tab"
    # still points here, so it is served as text rather than falling through
    # to a forced download. The guess_type fallback stays for anything else:
    # a manifest written before the PDF-only render layer.
    # ONLY TYPES THAT CANNOT RUN CODE ARE SHOWN INLINE. A page, an SVG or a script
    # opened from this app's own address would run with the app's rights, so
    # anything that is not a PDF, the Markdown text or a plain picture is sent
    # as a download instead. Every file prepared today is a PDF or Markdown, so
    # nobody sees a difference; this closes the fallback for older manifests.
    disposition = "inline"
    if target.suffix.lower() == ".pdf":
        media = "application/pdf"
    elif target.suffix.lower() == ".md":
        media = "text/markdown; charset=utf-8"
    else:
        media = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if media not in ("image/png", "image/jpeg", "image/gif", "image/webp", "text/plain"):
            media, disposition = "application/octet-stream", "attachment"

    from app.core.security import safe_filename
    # Plain ASCII in the header: a quote would end the value early, and a name in
    # another script cannot be sent in a header at all (it used to fail the request).
    shown = "".join(c if 32 <= ord(c) < 127 and c != '"' else "_"
                    for c in safe_filename(target.name))
    return FileResponse(
        target, media_type=media,
        headers={"Content-Disposition": f'{disposition}; filename="{shown}"'},
    )


@extraction_router.get("/clients/{client_id}/cases/{case_id}/preview-grid")
def preview_grid(client_id: str, case_id: str, id: str, user=Depends(current_user), team: Optional[str] = None):
    """The structural preview for a spreadsheet converted to Markdown.

    Reads back the JSON sidecar sheet_grid.py wrote at prepare time — never
    re-opens the original Excel file, never re-converts anything. That is
    what makes this trustworthy as a preview: the table the paraplanner sees
    here and the Markdown text extraction.py sends the model are written in
    the SAME pass of the SAME grid (see sheet_grid.convert_to_sheet_files),
    so there is no second rendering that could silently disagree with the
    first.
    """
    team_id = _team_of(user, team)
    from app.storage import disk

    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    manifest = disk.read_json(_manifest_path(team_id, client_id, case_id))
    if not isinstance(manifest, dict):
        raise HTTPException(404, "nothing prepared for this case")
    row = next((it for it in manifest.get("items", [])
                if it.get("id") == id and it.get("ok") and it.get("kind") == "sheet"
                and it.get("preview")), None)
    if row is None:
        raise HTTPException(404, "no spreadsheet preview for that id")

    prepared = paths.case_prepared(DEFAULT_FIRM, team_id, client_id, case_id).resolve()
    target = (prepared / Path(row["preview"]).name).resolve()
    if target.parent != prepared or not target.is_file():
        raise HTTPException(404, "preview file is no longer on disk — re-prepare the case")
    data = disk.read_json(target)
    if data is None:
        raise HTTPException(404, "preview file could not be read — re-prepare the case")
    return data


@extraction_router.put("/clients/{client_id}/cases/{case_id}/selection")
def save_selection(client_id: str, case_id: str, body: SelectionBody, user=Depends(current_user), team: Optional[str] = None):
    """Store which prepared documents this case will send. Ids are validated
    against the current manifest, so a stale tab cannot revive a document that
    a re-prepare has since dropped."""
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    from app.storage import disk
    manifest = disk.read_json(_manifest_path(team_id, client_id, case_id))
    valid = set(_selectable_ids(manifest))
    if not valid:
        raise HTTPException(400, "no prepared documents to select — prepare the case first")
    kept = [i for i in dict.fromkeys(body.selected) if i in valid]
    dropped = [i for i in body.selected if i not in valid]
    _write_selection(team_id, client_id, case_id, kept)
    return {"ok": True, "selected": kept, "count": len(kept),
            "available": len(valid), "ignored": dropped}


@extraction_router.get("/clients/{client_id}/cases/{case_id}/selection")
def get_selection(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    from app.storage import disk
    manifest = disk.read_json(_manifest_path(team_id, client_id, case_id))
    selected = _read_selection(team_id, client_id, case_id)
    available = _selectable_ids(manifest)
    return {
        "selected": selected or [],
        "available": available,
        # False for a case prepared before selection existed: it sends everything
        "selection_supported": bool(available),
        "sends_everything": selected is None,
    }


@extraction_router.post("/clients/{client_id}/cases/{case_id}/extract")
def extract(client_id: str, case_id: str, model_id: str = Form(None),
            reasoning_effort: str | None = Form(None),
            user=Depends(current_user), team: Optional[str] = None):
    """Render uploads, run the comprehension model, store draft CCM + token usage.

    Also missed by the teams migration: took no session, referenced `team_id`,
    and so raised NameError -> 500 on every call. See upload_files above.
    """
    team_id = _team_of(user, team)
    started = _time.time()
    case = CaseRepo(team_id).get(client_id, case_id)
    if not case:
        raise HTTPException(404, "case not found")

    up = paths.case_uploads(DEFAULT_FIRM, team_id, client_id, case_id)
    if not up.exists() or not any(up.iterdir()):
        raise HTTPException(400, "no uploaded documents to extract")

    if roa_case.linked(team_id, client_id, case_id):
        raise HTTPException(400, FRESH_ON_LINKED)
    selected = _read_selection(team_id, client_id, case_id)
    if selected is not None and not selected:
        raise HTTPException(400, NOTHING_SELECTED)

    CaseRepo(team_id).update(client_id, case_id, {"status": "extracting"})

    # Read what prepare produced. Falling back to a fresh render keeps a case
    # that predates the kept files working exactly as it did.
    from app.storage import disk
    rendered = _rendered_from_prepared(team_id, 
        client_id, case_id, disk.read_json(_manifest_path(team_id, client_id, case_id)))
    tmp = tempfile.mkdtemp() if rendered is None else None
    try:
        if rendered is None:
            rendered = render(up, Path(tmp))
        if selected is not None:
            rendered = _filter_rendered(rendered, selected)
            if not rendered.files:
                CaseRepo(team_id).update(client_id, case_id, {"status": "created"})
                raise HTTPException(
                    400, "the selected documents are no longer present — re-prepare the case")
        # ASSIGNED, NOT SUBMITTED. Whatever the browser sent is ignored: the
        # model and the reasoning effort are decided on the control panel. The
        # form fields are still accepted so an older cached page does not 422,
        # but their values go nowhere.
        try:
            model_id, reasoning_effort, usage_event = _tm.comprehension_for(case.purpose, DEFAULT_EXTRACTION_MODEL)
        except _tm.NotAssigned as exc:
            raise HTTPException(503, str(exc))
        reasoning_effort = _tm.effort_for(_tm.EXTRACTION)
        outcome = run_extraction(rendered, model_id=model_id,
                                 reasoning_effort=reasoning_effort)
    finally:
        if tmp:
            _safe_rmtree(tmp)

    stamp = _res_stamp("comprehension")
    record = {
        "ok": outcome.ok,
        "model_id": outcome.model_id,
        "tokens_in": outcome.tokens_in,
        "tokens_out": outcome.tokens_out,
        "error": outcome.error,
        "render_notes": outcome.render_notes,
        "files_read": outcome.files_read,
        "draft_ccm": outcome.ccm,
        "output_checks": outcome.output_checks,
        "raw_text": outcome.raw_text if not outcome.ok else "",
        # Which kit read these documents. The comprehension pass must never see
        # advice knowledge, so recording WHICH comprehension kit ran is also how
        # that separation stays auditable rather than merely intended.
        **stamp,
    }
    ExtractionRepo(team_id).save_result(client_id, case_id, record)

    # Usage goes to the control plane: counts and opaque ids, never a file name,
    # never document text. Extraction is one of the two most expensive
    # operations in the product and reported nothing until now, so every token
    # total on the dashboard was understated by roughly the cost of the work
    # that matters most.
    telemetry.record(
        "extraction.run",
        team_id=team_id, user_id=user.user_id, role=user.role,
        model=outcome.model_id,
        tokens_in=outcome.tokens_in, tokens_out=outcome.tokens_out,
        # REPORTED NOW. These were omitted, so extraction showed zero reasoning
        # and zero cached on every screen and every bill.
        reasoning_tokens=outcome.reasoning_tokens,
        cached_tokens=outcome.cached_tokens,
        ms=int((_time.time() - started) * 1000),
        ok=outcome.ok, error=outcome.error,
        res_version=stamp.get("res_version"),
        meta=outcome.run_meta,
    )

    if not outcome.ok:
        CaseRepo(team_id).update(client_id, case_id, {"status": "created"})

    return {
        "ok": outcome.ok,
        "model_id": outcome.model_id,
        "tokens_in": outcome.tokens_in,
        "tokens_out": outcome.tokens_out,
        "files_read": outcome.files_read,
        "render_notes": outcome.render_notes,
        "error": outcome.error,
        "has_draft": outcome.ccm is not None,
        "output_checks": outcome.output_checks,
    }


def _with_prepare(meta, seen: dict):
    """The run's details plus how long preparing took, when known."""
    out = dict(meta or {})
    if seen.get("prepare_ms") is not None:
        out["prepare_ms"] = seen["prepare_ms"]
    return out or None


@extraction_router.get("/clients/{client_id}/cases/{case_id}/extract-stream")
def extract_stream(client_id: str, case_id: str, request: Request, model_id: str = None,
                   reasoning_effort: str | None = None, run_id: str | None = None,
                   mode: str = "fresh", instruction: str | None = None,
                   user=Depends(current_user), team: Optional[str] = None):
    """Server-Sent Events stream of the extraction. Renders uploads, streams the
    model's output live to the browser, then persists the draft CCM + tokens.
    Uses GET so the browser's EventSource can consume it."""
    team_id = _team_of(user, team)
    from fastapi.responses import StreamingResponse
    from app.services.extraction import stream_extraction
    import json as _json

    case = CaseRepo(team_id).get(client_id, case_id)
    if not case:
        raise HTTPException(404, "case not found")
    up = paths.case_uploads(DEFAULT_FIRM, team_id, client_id, case_id)
    if not up.exists() or not any(up.iterdir()):
        raise HTTPException(400, "no uploaded documents to extract")

    # TWO WAYS TO RUN, chosen by the adviser and never guessed:
    #   fresh  read the selected documents and build a new picture (as always);
    #   add    read the selected (new) documents together with the picture that
    #          already exists and return ONE complete picture (kit C.12).
    # `add` with nothing to add to is refused here, before the stream opens, so
    # the browser gets a message it can show instead of a run that quietly
    # behaves as a fresh one.
    if mode not in ("fresh", "add"):
        raise HTTPException(400, "mode must be 'fresh' or 'add'")
    # THE ADVISER'S OWN NOTE FOR THIS RUN, if they wrote one. Checked here, before
    # the stream opens, so a note that is too long comes back as a message the
    # screen can show rather than a run that quietly sent something shorter.
    try:
        note = run_instruction.clean(instruction)
    except run_instruction.TooLong as exc:
        raise HTTPException(400, str(exc))
    if mode == "fresh" and roa_case.linked(team_id, client_id, case_id):
        raise HTTPException(400, FRESH_ON_LINKED)
    base_ccm, base_info = (None, None)
    if mode == "add":
        base_ccm, base_info = _current_picture(team_id, client_id, case_id)
        if base_ccm is None:
            raise HTTPException(400, "There is no existing picture to add to yet — "
                                     "run a fresh extraction first.")

    # Checked before the stream opens so the browser gets a real 400 it can show,
    # rather than a connection that opens and immediately reports an error event.
    selected = _read_selection(team_id, client_id, case_id)
    if selected is not None and not selected:
        raise HTTPException(400, NOTHING_SELECTED)
    # WHICH DOCUMENTS THIS RUN READ, by the same ids the document list uses, so the
    # list can later say "already read" on the right rows. files_read holds the
    # converted names (a .xlsx is read as a .md) and cannot be matched back.
    from app.storage import disk as _disk
    read_ids = list(selected) if selected is not None else \
        _selectable_ids(_disk.read_json(_manifest_path(team_id, client_id, case_id)))

    _here = activity.request_is_local(request)     # for the desktop pet

    def event_gen():
        # Outcome collected as the stream runs and reported ONCE from the
        # finally below, mirroring the pattern in readiness.py. It matters here:
        # a browser that closes the tab mid-extraction still cost the firm every
        # token spent up to that point, and an unreported expensive run is
        # exactly the gap that made the dashboard's totals fiction.
        _seen: dict = {}
        model_id = None
        started = _time.time()
        token = cancel.begin(run_id, user.user_id, "Extraction")
        stamp = _res_stamp("comprehension")
        CaseRepo(team_id).update(client_id, case_id, {"status": "extracting"})
        yield _sse({"type": "status", "stage": "preparing", "message": "Preparing documents…"})

        import tempfile
        from app.storage import disk
        rendered = _rendered_from_prepared(team_id, 
            client_id, case_id, disk.read_json(_manifest_path(team_id, client_id, case_id)))
        tmp = tempfile.mkdtemp() if rendered is None else None
        # The pet starts here, just before the try whose finally ends it.
        pet = activity.start(user.user_id, "Extraction", team_id=team_id, client_id=client_id,
                             case_id=case_id, local=_here)
        try:
            if rendered is None:
                rendered = render(up, Path(tmp))
            if selected is not None:
                rendered = _filter_rendered(rendered, selected)
                if not rendered.files:
                    CaseRepo(team_id).update(client_id, case_id, {"status": "created"})
                    _seen.update(ok=False, error="selected documents missing")
                    yield _sse({"type": "error",
                                "error": "The selected documents are no longer present — "
                                         "re-prepare the case."})
                    return
            # ASSIGNED HERE TOO. The streaming route takes its model as a query
            # parameter, which is even easier to edit than a form field.
            try:
                model_id, reasoning_effort, usage_event = _tm.comprehension_for(case.purpose, DEFAULT_EXTRACTION_MODEL)
            except _tm.NotAssigned as exc:
                CaseRepo(team_id).update(client_id, case_id, {"status": "created"})
                _seen.update(ok=False, error=str(exc), meta={"front": "AI", "cat": "route"})
                yield _sse({"type": "error", "error": str(exc)})
                return
            reasoning_effort = _tm.effort_for(_tm.EXTRACTION)
            final = None
            failure = None
            for ev in stream_extraction(rendered, model_id=model_id,
                                        reasoning_effort=reasoning_effort,
                                        base_ccm=base_ccm, instruction=note):
                if ev["type"] == "status" and ev.get("stage") == "reading" \
                        and "prepare_ms" not in _seen:
                    _seen["prepare_ms"] = int((_time.time() - started) * 1000)
                elif ev["type"] == "error":
                    failure = ev
                # Between chunks — the only point the loop is not blocked
                # inside the provider call. The case goes back to its previous
                # status so a stopped extraction does not leave it stuck
                # reading "extracting" forever.
                if token is not None and token.cancelled():
                    CaseRepo(team_id).update(client_id, case_id, {"status": "created"})
                    _seen.update(ok=False, error="cancelled",
                                 tokens_in=(final or {}).get("tokens_in", 0),
                                 tokens_out=(final or {}).get("tokens_out", 0))
                    yield _sse({"type": "cancelled"})
                    return
                if ev["type"] == "complete":
                    final = ev
                    # The whole workbooks are for the stored draft, not the wire:
                    # the browser re-reads the draft when it opens Verify.
                    if ev.get("ccm") and ("tables" in ev["ccm"] or "supplementary" in ev["ccm"]):
                        ev = {**ev, "ccm": {k: v for k, v in ev["ccm"].items()
                                            if k not in ("tables", "supplementary")}}
                yield _sse(ev)

            # persist the outcome (same shape as the non-streaming path)
            if final and final.get("ok"):
                record = {"ok": True, "model_id": final["model_id"],
                          "tokens_in": final["tokens_in"], "tokens_out": final["tokens_out"],
                          "error": None, "render_notes": final.get("render_notes", []),
                          "files_read": final["files_read"], "draft_ccm": final["ccm"],
                          "output_checks": final.get("output_checks", []),
                          "mode": mode, "base": base_info,
                          "instruction": note,
                          "read_ids": read_ids,
                          "merge_report": final.get("merge_report"),
                          "tables_report": final.get("tables_report"),
                          "raw_text": "", **stamp}
                ExtractionRepo(team_id).save_result(client_id, case_id, record)
                _seen.update(ok=True, model=final["model_id"],
                             tokens_in=final["tokens_in"], tokens_out=final["tokens_out"],
                             reasoning_tokens=final.get("reasoning_tokens", 0),
                             cached_tokens=final.get("cached_tokens", 0),
                             meta=_with_prepare(final.get("run_meta"), _seen))
            else:
                src = final or failure or {}
                err = src.get("error", "extraction failed")
                record = {"ok": False, "model_id": model_id, "tokens_in": src.get("tokens_in", 0),
                          "tokens_out": src.get("tokens_out", 0), "error": err,
                          "render_notes": [], "files_read": [f.name for f in rendered.files],
                          "draft_ccm": None, "raw_text": src.get("raw_text", ""),
                          "mode": mode, "base": base_info, "read_ids": read_ids,
                          "instruction": note, **stamp}
                ExtractionRepo(team_id).save_result(client_id, case_id, record)
                CaseRepo(team_id).update(client_id, case_id, {"status": "created"})
                _seen.update(ok=False, error=err, model=model_id,
                             tokens_in=src.get("tokens_in", 0),
                             tokens_out=src.get("tokens_out", 0),
                             reasoning_tokens=src.get("reasoning_tokens", 0),
                             cached_tokens=src.get("cached_tokens", 0),
                             meta=_with_prepare(src.get("run_meta"), _seen))
        except Exception as exc:                                       # noqa: BLE001
            # UNHANDLED IS NOT AN OPTION ON A GENERATOR THAT IS ALREADY
            # STREAMING. Before this, nothing between the try above and the
            # finally below caught anything, so any exception — reading a
            # prepared file, building the model payload, anything — escaped
            # event_gen() entirely. FastAPI/Starlette can only answer that by
            # dropping the connection outright; the browser's EventSource
            # sees a bare network failure and shows "Stream connection lost",
            # with the real cause visible nowhere but a server console nobody
            # was watching. A KIT FAILURE IS AN OUTCOME, NOT AN EXCEPTION
            # already governs the non-streaming path (run_extraction) for
            # exactly this reason; this generator had no equivalent.
            import traceback
            traceback.print_exc()
            CaseRepo(team_id).update(client_id, case_id, {"status": "created"})
            _seen.update(ok=False, error=f"{type(exc).__name__}: {exc}",
                         meta={"front": "app", "cat": "server"})
            yield _sse({"type": "error",
                        "error": f"Extraction failed: {exc}"})
        finally:
            # Only a fallback render made a temp dir; the prepared files are
            # the case's own and must survive the request.
            if tmp:
                _safe_rmtree(tmp)
            cancel.end(run_id)
            activity.finish(pet, activity.outcome_of(_seen))
            # Exactly once per generator, on every exit path — completion,
            # error, or the client hanging up. record() never raises and never
            # blocks, so it is safe in a finally.
            telemetry.record(
                "extraction.run",
                team_id=team_id, user_id=user.user_id, role=user.role,
                model=_seen.get("model", model_id),
                tokens_in=_seen.get("tokens_in", 0),
                tokens_out=_seen.get("tokens_out", 0),
                reasoning_tokens=_seen.get("reasoning_tokens", 0),
                cached_tokens=_seen.get("cached_tokens", 0),
                meta=_seen.get("meta"),
                ms=int((_time.time() - started) * 1000),
                ok=_seen.get("ok", False),
                # An empty _seen means the generator was closed before any
                # terminal branch ran, which is a disconnect rather than a
                # failure of the model. Worth telling apart on the dashboard.
                error=_seen.get("error") if _seen else
                      "the stream ended before the extraction finished",
                res_version=stamp.get("res_version"),
            )

    return StreamingResponse(event_gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _sse(obj) -> str:
    import json as _json
    return f"data: {_json.dumps(obj)}\n\n"


@extraction_router.get("/clients/{client_id}/cases/{case_id}/extraction")
def get_extraction(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    team_id = _team_of(user, team)
    rec = ExtractionRepo(team_id).get_result(client_id, case_id)
    if not rec:
        return {"exists": False}
    return {"exists": True, **rec}


def _current_picture(team_id: str, client_id: str, case_id: str):
    """The picture an extension would build on: the newer of the saved CCM (which
    carries every edit the adviser has made and approved) and the latest finished
    extraction (which may be a draft not yet approved, such as an earlier addition
    that is still being checked). Taking only the saved CCM would silently drop an
    unapproved earlier addition; taking only the draft would drop the adviser's
    edits. Newest wins, and says which it was."""
    from app.services import run_history
    saved = CCMRepo(team_id).get_current(client_id, case_id)
    good = run_history.latest_good_extraction(team_id, client_id, case_id)
    saved_at = (saved or {}).get("_saved_at") or ""
    draft_at = (good or {}).get("saved_at") or ""
    if good is not None and (saved is None or draft_at > saved_at):
        return good["draft_ccm"], {"source": "draft", "run_id": good.get("run_id"), "saved_at": draft_at}
    if saved is not None:
        return saved, {"source": "saved", "version": CCMRepo(team_id).get_version(client_id, case_id),
                       "saved_at": saved_at}
    return None, None


def tables_meta(team_id: str, client_id: str, case_id: str, ccm: Optional[dict]) -> dict:
    """What the screens need to say about the spreadsheets attached to a picture:
    for each, whether the workbook in the case is still the version attached."""
    from app.services import ccm_tables, supplements
    from app.storage import disk as _d
    if not isinstance(ccm, dict) or not (ccm_tables.tables_of(ccm) or supplements.entries_of(ccm)):
        return {"state": {}, "links": {}, "supplements": {}}
    manifest = _d.read_json(_manifest_path(team_id, client_id, case_id))
    return {
        "supplements": supplements.state_of(ccm, manifest),
        "state": ccm_tables.state_of(ccm, manifest),
        "links": {t["table_id"]: ccm_tables.linked_params(ccm, t) for t in ccm_tables.tables_of(ccm)},
    }


def canonical_tables_for_save(team_id: str, client_id: str, case_id: str, ccm: dict) -> dict:
    """The picture to save, with its tables replaced by the app's stored versions
    (see ccm_tables.canonical_on_save). The stored versions are those of the saved
    CCM and of the latest finished extraction — the two pictures Verify can load."""
    from app.services import ccm_tables, picture, run_history, supplements
    ccm = picture.settle(ccm)
    if not isinstance(ccm, dict):
        return ccm
    tables = bool(ccm_tables.tables_of(ccm)) or "tables" in ccm
    if not tables and supplements.KEY not in ccm:
        return ccm
    saved = CCMRepo(team_id).get_current(client_id, case_id)
    good = run_history.latest_good_extraction(team_id, client_id, case_id)
    stored = [saved, (good or {}).get("draft_ccm")]
    if tables:
        ccm = ccm_tables.canonical_on_save(ccm, stored)
    return supplements.canonical_on_save(ccm, stored)


@extraction_router.get("/clients/{client_id}/cases/{case_id}/verify-source")
def verify_source(client_id: str, case_id: str, prefer: Optional[str] = None,
                  user=Depends(current_user), team: Optional[str] = None):
    """What the Verify UI loads: the saved CCM if one exists (re-verify), else the
    latest draft. Lets the advisor resume verification.

    A NEWER EXTRACTION IS NEVER HIDDEN. This used to return the saved CCM whenever
    one existed, so a re-run after approval produced a draft nobody could open.
    The saved CCM is still what loads by default — the adviser's approved work is
    never swapped out from under them — but when a later extraction exists the
    reply says so (`newer_draft`) and `prefer=draft` loads it. The saved CCM stays
    on disk until the draft is approved, so choosing the draft loses nothing.
    """
    from app.services import run_history
    team_id = _team_of(user, team)
    ccm_repo = CCMRepo(team_id)
    saved = ccm_repo.get_current(client_id, case_id)
    version = ccm_repo.get_version(client_id, case_id)
    good = run_history.latest_good_extraction(team_id, client_id, case_id)
    saved_at = (saved or {}).get("_saved_at") or ""
    draft_at = (good or {}).get("saved_at") or ""
    newer = good is not None and (saved is None or draft_at > saved_at)

    def _run_info(rec):
        return {"run_id": rec.get("run_id"), "at": rec.get("saved_at"), "mode": rec.get("mode") or "fresh",
                "files_read": rec.get("files_read") or []}

    merge = None
    if good is not None and (good.get("mode") == "add") and good.get("merge_report"):
        merge = {**_run_info(good), **good["merge_report"]}

    if saved is not None and not (prefer == "draft" and good is not None):
        return {"source": "ccm", "version": version, "ccm": saved,
                "newer_draft": _run_info(good) if newer else None, "merge": merge,
                "tables_meta": tables_meta(team_id, client_id, case_id, saved)}
    if good is not None:
        return {"source": "draft", "version": version, "ccm": good["draft_ccm"],
                "newer_draft": None, "merge": merge,
                "replaces_saved": saved is not None,
                "tables_meta": tables_meta(team_id, client_id, case_id, good["draft_ccm"])}
    return {"source": "none", "version": 0, "ccm": None, "newer_draft": None, "merge": None}


@extraction_router.get("/clients/{client_id}/cases/{case_id}/extraction/runs")
def extraction_runs(client_id: str, case_id: str, user=Depends(current_user), team: Optional[str] = None):
    """Every extraction this case has had, newest first, with when and how."""
    from app.services import run_history
    team_id = _team_of(user, team)
    if not CaseRepo(team_id).get(client_id, case_id):
        raise HTTPException(404, "case not found")
    return {"runs": run_history.list_runs("extraction", team_id, client_id, case_id)}


@extraction_router.get("/clients/{client_id}/cases/{case_id}/extraction/runs/{run_id}")
def extraction_run(client_id: str, case_id: str, run_id: str,
                   user=Depends(current_user), team: Optional[str] = None):
    """One earlier run, read-only, as it was."""
    from app.services import run_history
    team_id = _team_of(user, team)
    rec = run_history.get_run("extraction", team_id, client_id, case_id, run_id)
    if rec is None:
        raise HTTPException(404, "run not found")
    return {"exists": True, **rec}
