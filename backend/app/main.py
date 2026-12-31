"""
Application entry point. `uvicorn app.main:app --reload`.
"""
import warnings

# The extraction endpoint uses a `model_id` form field. Pydantic reserves the
# `model_` prefix for its own internals and warns about the (harmless) overlap.
# We use `model_id` deliberately (it's the user-selected model), so silence it.
warnings.filterwarnings(
    "ignore",
    message='Field "model_id" .* has conflict with protected namespace "model_".*',
)

import logging

# The rotating file log goes in before anything else logs, so start-up problems
# are in it too. Never raises.
from app.core import logsetup as _logsetup
_logsetup.install()

# The passphrase lock sits under every file read and write, so it goes in before anything that
# might touch the data folder. It does nothing until a passphrase has been set.
from app.storage import vault as _vault
_vault.install()

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core import security as _security

from app.core import settings as _settings
from app.core.settings import BASE_DIR
from app.version import APP_VERSION

from app.routers.api import api
from app.routers.auth import auth_router
from app.routers.lock import router as lock_router
from app.routers.extraction import extraction_router
from app.routers.compliance import compliance_router
from app.routers.drafting import drafting_router
from app.routers.readiness import readiness_router
from app.routers.adviser_share import adviser_share_router
from app.routers.roa import roa_router
from app.routers.chat import chat_router
from app.routers.models import models_router
from app.routers.settings import settings_router
from app.routers.backup import backup_router
from app.routers.usage import usage_router
from app.routers.pets import pets_router
from app.routers.activation import activation_router
from app.routers.fleet import fleet_router
from app.routers.recovery import recovery_router
from app.services.fleet_http import FleetMiddleware

app = FastAPI(title="Paraplanner Platform API", version="0.3.0")

# CORS is for the DEV SERVER ONLY.
#
# In production the frontend is served by this same app (see the bottom of this
# file), so the browser's origin and the API's origin are identical and CORS
# never applies. It matters only when Vite runs on port 5173 against a backend
# on 8000.
#
# allow_origins=["*"] is gone and cannot come back: the session is a cookie
# now, and a wildcard origin with credentials is exactly the combination that
# lets any website a paraplanner visits issue authenticated requests to their
# workbench. Browsers refuse the pairing outright, so the wildcard would
# silently break login rather than merely being unsafe.
_dev_origins = [o.strip() for o in
                str(_settings.get("PP_DEV_ORIGINS",
                                  "http://localhost:5173,http://127.0.0.1:5173")).split(",")
                if o.strip()]
# INNERMOST: while the passphrase lock is closed nothing behind it answers.
from app.routers.lock import LockGate  # noqa: E402
app.add_middleware(LockGate)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_dev_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# It sees every request, records server faults, and notes which screen build
# each browser is running. Plain ASGI so streaming is untouched.
app.add_middleware(FleetMiddleware)

# OUTERMOST: the security gate (core/security.py). Refuses a path that tries to
# leave its folder, an address this PC is not called (DNS rebinding) and a
# state-changing request from another website (CSRF), before anything else runs;
# and puts the protective headers, including the page's Content-Security-Policy,
# on every response. Plain ASGI as well, so streamed replies are untouched.
app.add_middleware(_security.SecurityMiddleware,
                   index_html=BASE_DIR.parent / "frontend" / "dist" / "index.html",
                   dev_origins=_dev_origins)


from fastapi.exceptions import RequestValidationError  # noqa: E402

_FIELD_NAMES = {"username": "user ID", "password": "password", "new_password": "new password",
                "current_password": "current password", "display_name": "name",
                "licence_key": "licence key", "control_url": "activation address"}


@app.exception_handler(RequestValidationError)
async def _invalid_request(request: Request, exc: RequestValidationError):
    """A request whose fields are the wrong shape gets ONE plain sentence.

    FastAPI's own answer was a list of technical records, which the screen showed
    as "422" -- and each record carried the offending value back, so a 20 MB
    "password" was sent straight back to whoever sent it. Now: what was wrong, in
    words, and never the value itself.
    """
    parts = []
    for e in exc.errors()[:3]:
        loc = [str(x) for x in e.get("loc", ()) if x not in ("body", "query", "path", "header")]
        field = _FIELD_NAMES.get(loc[-1], loc[-1].replace("_", " ")) if loc else "the request"
        kind = str(e.get("type", ""))
        limit = (e.get("ctx") or {}).get("max_length")
        if kind == "string_too_long" and limit:
            parts.append(f"the {field} is too long (at most {limit:,} characters)")
        elif kind in ("missing", "value_error.missing"):
            parts.append(f"the {field} is missing")
        elif kind.startswith("json") or field == "the request":
            parts.append("the request could not be read")
        else:
            parts.append(f"the {field} is not in the expected form")
    text = "; ".join(dict.fromkeys(parts)) or "the request could not be read"
    return JSONResponse({"detail": text[0].upper() + text[1:] + "."}, status_code=422)


@app.exception_handler(_security.UnsafeName)
async def _unsafe_name(request: Request, exc: _security.UnsafeName):
    """An id that would leave its folder ("..", "a/b") gets the same answer as an
    id that does not exist. Saying more would only help someone probing."""
    return JSONResponse({"detail": "not found"}, status_code=404)

app.include_router(fleet_router)       # /api/build, /api/client-error
app.include_router(recovery_router)    # forgotten password/user ID, terms, copyright notice
app.include_router(auth_router)
app.include_router(lock_router)        # the passphrase: set, unlock, lock
app.include_router(api)
app.include_router(extraction_router)
app.include_router(readiness_router)   # readiness review — comprehension pass B
app.include_router(adviser_share_router)  # the shared case space with an adviser
app.include_router(compliance_router)  # compliance reviews of a finished document
app.include_router(roa_router)         # what a record of advice stands on
app.include_router(drafting_router)    # the SoA and RoA section
app.include_router(chat_router)        # built-in chat area (SoA chat lives here)
app.include_router(models_router)      # model list, live catalog check, probe
app.include_router(settings_router)    # owner-only settings page (keys, licence)
app.include_router(backup_router)      # backups, and every delete (owner only)
app.include_router(usage_router)       # firm / team / member usage, named
app.include_router(pets_router)        # desktop pets: settings + the overlay's feed
app.include_router(activation_router)  # licence activation — works before signup


@app.on_event("startup")
def _init_control_db():
    """Create the accounts tables. Safe on every start, required on the first."""
    from app.storage import db
    from app.services import auth
    # This PC's own names, for the address check. Looked up off the request path.
    _security.start_learning_names()

    def open_database():
        db.init_db()
        db.ensure_columns()
        # Session tokens are kept only as hashes from 0.7.22. Converts any older row
        # in place, so everybody who is signed in stays signed in.
        auth.migrate_sessions()
        # Expired rows are harmless but accumulate forever on a host that runs for
        # months; clearing them at boot keeps the sessions table honest.
        auth.purge_expired_sessions()

    _vault.when_unlocked(open_database)


@app.on_event("startup")
def _start_adviser_share():
    """Keep cases shared with an adviser in step."""
    from app.services import adviser_share
    adviser_share.start_background()


@app.on_event("startup")
def _record_start():
    """Check the install against its manifest before the first check-in is sent."""
    from app.services import fleet
    _vault.when_unlocked(fleet.on_startup)


@app.on_event("startup")
def _start_telemetry():
    """Announce this install and begin reporting usage.

    On a background thread: a slow or unreachable control plane must not delay
    the app coming up, and a firm whose internet is down still needs to work.
    """
    from app.services import telemetry
    _vault.when_unlocked(telemetry.start)

    # Same reasoning, same thread model: the lease check must never hold up
    # startup. An app that cannot reach its licence service still opens, and
    # stays open for the whole grace period.
    from app.services import lease
    _vault.when_unlocked(lease.start)

    # Polls for a signed removal order. Harmless on a channel with no
    # removal_pubkey set — see services/removal.py for why it still starts.
    from app.services import removal
    _vault.when_unlocked(removal.start)


@app.on_event("startup")
def _warn_if_data_left_behind():
    """Say loudly if cases are sitting in the old in-app data folder.

    The data root moved out of the application directory. Someone updating in
    place would otherwise start a server that reads an empty folder, see no
    clients, and reasonably conclude the app had eaten their work.
    """
    from app.core.settings import check_data_location
    msg = check_data_location()
    if msg:
        import logging
        for line in msg.splitlines():
            logging.getLogger("paraplanner").warning(line)


def _signed_in(request: Request, owner: bool = False):
    """The signed-in user for a diagnostic route, or None. No lease lock here: a
    diagnostic must still answer on a locked install -- that is when it is needed."""
    from app.routers.auth import COOKIE_NAME
    from app.services import auth
    user = auth.user_for_token(request.cookies.get(COOKIE_NAME) or "")
    if user is None or (owner and not user.is_owner):
        return None
    return user


def _diagnostics_allowed(request: Request, owner: bool = False) -> None:
    """Diagnostics answer on this PC itself, or to someone signed in.

    They used to answer anyone on the office network, and /config named the data
    folder and the settings file -- the map for the file-read hole fixed in the
    same release. A support call is still easy: open the address on the host PC,
    or sign in first."""
    if _security.is_loopback(_security.client_ip(request)):
        return
    if _signed_in(request, owner=owner) is None:
        raise HTTPException(401, "sign in to see this")


@app.get("/health")
def health(request: Request):
    # `version` lets the update service prove the NEW code is the code answering
    # (an old process that is still running would report the old version here).
    # The update service runs ON this PC, so it still gets everything. Another PC
    # on the network is told only that the app is up -- which version is running
    # is a gift to somebody looking for a known weakness.
    from app.services import fleet
    if not _security.is_loopback(_security.client_ip(request)) and \
            _signed_in(request) is None:
        return {"status": "ok"}
    return {"status": "ok", "version": APP_VERSION, "ui_build": fleet.ui_build(),
            "started_at": int(fleet.START_TIME)}


@app.get("/config")
def get_config(request: Request):
    """What is configured, and where each value came from. Secrets are masked.

    `data_root` is here because the single most useful thing to know when an
    install misbehaves is which folder it is actually reading.

    On this PC, or for the signed-in owner. Settings > This installation shows
    the same folders to the owner.
    """
    _diagnostics_allowed(request, owner=True)
    from app.core import settings as st
    return {
        "data_root": str(st.DATA_ROOT),
        "settings_file": str(st.SETTINGS_FILE),
        "settings": st.all_settings(),
    }


@app.on_event("shutdown")
def _close_office():
    """Quit any Word or Excel this process started.

    THE ONE PLACE THAT ENDS AN OFFICE SESSION. Without it every stop leaked a
    Word process: the teardown lived in a daemon thread's `finally`, which does
    not run at process exit. Orphans accumulate, one eventually sits on a modal
    dialog, and the next conversion fails with "RPC server is unavailable" —
    on a machine where the same document converted fine an hour before.

    Registered with atexit as well as here, because a firm's machine gets shut
    down in ways FastAPI never hears about.
    """
    try:
        from app.services import office_bridge
        office_bridge.shutdown()
    except Exception as exc:                        # noqa: BLE001
        # Never let cleanup stop the app from exiting. A leaked Word is a
        # nuisance; a server that will not close is a support call.
        logging.getLogger("paraplanner.office").warning(
            "Office shutdown did not complete: %s", exc)


import atexit as _atexit
_atexit.register(_close_office)


@app.get("/health/res")
def health_res(request: Request):
    """Is the kit service reachable and is this licence accepted?

    Per-kit rather than one boolean: a service that is up but missing the SoA
    kit is a different problem from a revoked key, and the two need different
    phone calls. Returns versions too, which is what a support conversation
    actually needs to start from.
    """
    _diagnostics_allowed(request)
    from app.services import res_client
    return res_client.service_health()


@app.get("/health/conversion")
def health_conversion(request: Request):
    """Can this machine convert documents, and if not, why not?

    Its own endpoint because "conversion is broken" was previously only
    discoverable by uploading a file and reading a misleading note. Word, Excel
    and PowerPoint are each probed by name, so a machine missing only
    PowerPoint says so instead of failing every document.
    """
    _diagnostics_allowed(request)
    from app.services import office_bridge
    return office_bridge.available()


# --------------------------------------------------------------------------- #
# The frontend, served by this same app
# --------------------------------------------------------------------------- #
#
# ONE PORT, ONE ORIGIN, AND THAT IS WHAT MAKES THE LAN WORK.
#
# The frontend used to be a separate dev server calling a hardcoded
# http://localhost:8000. That works on the machine running the server and
# nowhere else: another PC or a phone loads the page and then calls localhost
# on ITSELF, where nothing is listening. Serving the built files from here
# means the page always calls back to whatever address the browser used, with
# nothing to configure per device.
#
# MOUNTED LAST, DELIBERATELY. The catch-all below answers any path that no API
# route claimed. Registering it earlier would swallow /api/... and every
# endpoint would return the HTML shell instead of JSON.

_FRONTEND = BASE_DIR.parent / "frontend" / "dist"

# HOW THE BROWSER IS TOLD WHAT IT MAY KEEP.
#
# Without any Cache-Control, Starlette sends only Last-Modified and an ETag, and
# a browser is then ALLOWED to decide for itself how long to reuse the page
# without asking ("heuristic freshness", a fraction of the file's age). A page
# built months ago can be reused for days. So an update installed on the host
# could be invisible in a browser that had simply been told nothing: the server
# said 0.7.13, the screen was the old one, and both were telling the truth.
#
#   index.html and every non-hashed file  -> no-cache: ALWAYS ask the server, and
#                                            the ETag makes "nothing changed" a
#                                            tiny 304 reply
#   /assets/<name>-<hash>.js|css          -> immutable for a year: the file name
#                                            changes whenever the content does,
#                                            so it can never go stale
_REVALIDATE = {"Cache-Control": "no-cache, must-revalidate"}

# What a request for a built file may look like. Each folder or file name starts
# with a letter, digit, dash or underscore (so never "." or ".."), and holds only
# letters, digits, dot, dash and underscore -- no drive letter, no colon, no
# backslash, no share. Every file Vite writes into dist/ fits.
import re
_SPA_PATH = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)*")
_ASSET_PATH = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*(?:[/\\][A-Za-z0-9_-][A-Za-z0-9._-]*)*")
_IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}

if _FRONTEND.is_dir():
    from fastapi.responses import FileResponse, Response
    from fastapi.staticfiles import StaticFiles
    # Starlette's own exception class: StaticFiles raises THAT one for a missing
    # file, and FastAPI's HTTPException is a subclass of it, not the other way.
    from starlette.exceptions import HTTPException as _StarletteHTTPException

    class _Assets(StaticFiles):
        """/assets, with long-lived caching, and a way out for a stale page.

        A page cached from an older build asks for assets whose hashed names no
        longer exist. A bare 404 leaves a blank screen the person can do nothing
        about. For a missing .js file we instead return a tiny script that
        reloads the page ONCE with a cache-busting query string, which makes the
        browser fetch the current index.html and with it the current assets.
        """

        async def get_response(self, path, scope):
            # Only plain file names under /assets: a built asset is always
            # name-hash.ext. Anything else (a drive, a share, a climb out of the
            # folder) is answered 404 before the file system is asked about it.
            if not _ASSET_PATH.fullmatch(path or "") or ".." in re.split(r"[/\\]", path):
                raise _StarletteHTTPException(404)
            try:
                resp = await super().get_response(path, scope)
            except _StarletteHTTPException as exc:
                if exc.status_code == 404 and path.endswith((".js", ".mjs")):
                    return Response(_HEAL_JS, media_type="application/javascript",
                                    headers={"Cache-Control": "no-store"})
                raise
            if resp.status_code == 404 and path.endswith((".js", ".mjs")):
                return Response(_HEAL_JS, media_type="application/javascript",
                                headers={"Cache-Control": "no-store"})
            if resp.status_code in (200, 304):
                resp.headers["Cache-Control"] = _IMMUTABLE["Cache-Control"]
            return resp

    # Guarded by sessionStorage, so a genuinely broken install cannot loop.
    _HEAL_JS = """try{var k='pp_heal',n=Number(sessionStorage.getItem(k)||0);
if(n<2){sessionStorage.setItem(k,String(n+1));
location.replace('/?ui='+Date.now());}}catch(e){}
"""

    app.mount("/assets", _Assets(directory=_FRONTEND / "assets"), name="assets")

    _FRONTEND_ROOT = _FRONTEND.resolve()

    def _frontend_file(full_path: str):
        """The built file a URL names, or None.

        THIS WAS THE WORST HOLE IN THE APP. It used to be `_FRONTEND / full_path`
        and `is_file()`, with no other check: //etc/passwd, or ../../ climbs, or
        on Windows a C:/ path or a //server/share path, all named a file
        OUTSIDE the frontend folder, and it was sent -- settings.json with the
        firm's keys, control.db with every account, any client document -- to
        anybody on the network, with no sign-in. (A share path would also have
        made Windows hand this PC's login hash to that server.)

        Now: the path must look like a file the build makes (letters, digits,
        dot, dash, underscore, in plain folders), and the resolved file must sit
        inside the frontend folder. Checked BEFORE the disk is touched, so a
        share path never causes a network connection at all.
        """
        if not full_path or len(full_path) > 1024 or not _SPA_PATH.fullmatch(full_path):
            return None
        try:
            candidate = (_FRONTEND / full_path).resolve()
            if _FRONTEND_ROOT not in candidate.parents:
                return None
            return candidate if candidate.is_file() else None
        except OSError:                 # a name too long for the disk: no such file
            return None

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        """Serve the app shell for any non-API path.

        React Router owns the URL once the page is open, so a browser reloading
        on /clients/cli_123/cases/... asks THIS server for a path no route
        knows. Returning index.html lets the router take it from there — which
        is why a hard refresh deep in the app does not 404.
        """
        if full_path.startswith(("api/", "health", "config")):
            raise HTTPException(404, "not found")
        found = _frontend_file(full_path)
        if found is not None:
            return FileResponse(found, headers=_REVALIDATE)
        return FileResponse(_FRONTEND / "index.html", headers=_REVALIDATE)
