"""Every route, attacked the same way, automatically.

    python tests/route_abuse_test.py            (add -v to list every finding)

WHY THIS EXISTS. Hand-written security checks only cover the routes somebody thought
of. This suite reads the app's own list of routes -- every one, including any added
next month -- and puts each through the same attacks:

  1. NOBODY SIGNED IN, from another PC: nothing but the public sign-in routes answers,
     and nothing ever returns a client's data.
  2. ANOTHER TEAM: a member of team B calls every route with team A's ids (and with
     team=A): none of team A's data comes back, and none of it is changed.
  3. HOSTILE VALUES in every id, every query value and every body field: "..",
     path tricks, device names, huge text, wrong types, script, database-injection
     text, emoji. The app may refuse -- it must never crash (500), hang, show a
     Python traceback or reflect script into a page.
  4. ANOTHER WEBSITE: every route that changes something refuses a request sent
     from another website's page.
  5. ANOTHER NAME: every route refuses an address this PC does not have.

The rules are the same for every route, so a new route is tested the day it is
added without anyone remembering to. Network calls are cut off (the model, the
licence service), so nothing leaves the machine.
"""
from __future__ import annotations

import faulthandler
import io
import json
import os
import sys
import tempfile
import time
import urllib.parse

_TMP = tempfile.mkdtemp(prefix="pp-abuse-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import _winnames                                         # noqa: E402
import test_activation_support                           # noqa: E402
# Windows refuses  " < > | ? *  in a file name; Linux does not. With this on, a route
# that lets such a name reach the disk crashes HERE, on Linux, as it would on the
# owner's PC (see _winnames.py). Does nothing when the suite runs on Windows itself.
_winnames.install()
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL", "PP_ALLOWED_HOSTS"):
    os.environ.pop(stray, None)

import httpx                                              # noqa: E402
from fastapi.routing import APIRoute                      # noqa: E402
from fastapi.testclient import TestClient                 # noqa: E402
from app.main import app                                  # noqa: E402
from app.core import security                             # noqa: E402
from app.services import net, model_router, extraction as xs, readiness as rd  # noqa: E402

# A request that never comes back would otherwise end in preflight's time limit with no
# word of where. This prints every thread's position first.
faulthandler.dump_traceback_later(840, exit=True)
VERBOSE = "-v" in sys.argv
PASS = FAIL = 0
FINDINGS: list[str] = []


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f"\n         {str(detail)[:600]}" if detail else ""))


# ---- nothing leaves the machine ------------------------------------------------
def _offline(*a, **k):
    raise httpx.ConnectError("offline in route_abuse_test")


net.post = net.get = _offline                              # type: ignore
net.client = lambda **kw: (_ for _ in ()).throw(httpx.ConnectError("offline"))  # type: ignore

PIC = {"subjects": [{"subject_id": "s1", "display_name": "Alex"}],
       "documents": [{"doc_id": "d1", "filename": "factfind.xlsx"}],
       "areas": [{"area_id": "a1", "label": "Income", "parameters": [
           {"param_id": "p1", "label": "Salary", "value": 90000, "status": "established",
            "provenance": [{"doc_id": "d1", "page": 1, "excerpt": "x"}]}]}],
       "narratives": [], "observations": []}


def fake_stream(**kw):
    yield {"type": "reasoning", "text": "thinking"}
    yield {"type": "delta", "text": json.dumps(PIC)}
    yield {"type": "done", "text": json.dumps(PIC), "tokens_in": 10, "tokens_out": 5}


model_router.router.stream = fake_stream
xs.comprehension_system_prompt = lambda: "test system prompt"
rd.readiness_system_prompt = lambda: "test review prompt"
rd.res_info = lambda: {"chars": 18}
rd._est_tokens_of_res.cache_clear()
import app.routers.chat as _chat                           # noqa: E402
_chat._known_model = lambda mid: True

MARK = "ALPHAMARKER"          # in every name team A gives its data


def from_ip(ip):
    async def asgi(scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            scope = dict(scope)
            scope["client"] = (ip, 50123)
        await app(scope, receive, send)
    return asgi


def client(ip=None):
    return TestClient(from_ip(ip) if ip else app, raise_server_exceptions=False)


def relicense():
    test_activation_support.license_this_install()
    security.login_guard.reset()


# =========================================================================== #
print("\n-- setting up two teams with real data ------------------------------")
# =========================================================================== #
boot = TestClient(app)
boot.__enter__()
A = client()
A.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                 "display_name": "Owner"})
meA = A.get("/api/auth/me").json()
teamA = meA["team_id"]
teamB = A.post("/api/auth/teams", json={"name": "Team B"}).json()["team_id"]
A.post("/api/auth/users", json={"username": "bob", "password": "bob-member-pw-1",
                                "display_name": "Bob", "role": "member", "team_id": teamB})
A.post("/api/auth/users", json={"username": "tina", "password": "tina-admin-pw-1",
                                "display_name": "Tina", "role": "team_admin", "team_id": teamB})
users = {u["username"]: u["user_id"] for u in A.get("/api/auth/users").json()}

advA = A.post("/api/advisors", json={"name": f"{MARK} Adviser"}).json()["advisor_id"]
cliA = A.post("/api/clients", json={"display_name": f"{MARK} Client", "advisor_id": advA}).json()["client_id"]
caseA = A.post(f"/api/clients/{cliA}/cases", json={"client_id": cliA, "year": "2026",
                                                   "name": f"{MARK} Case"}).json()["case_id"]
baseA = f"/api/clients/{cliA}/cases/{caseA}"
from openpyxl import Workbook                              # noqa: E402
wb = Workbook(); wb.active["A1"] = f"{MARK} fact find. Salary 90,000."
buf = io.BytesIO(); wb.save(buf)
A.post(f"{baseA}/upload", files={"files": ("factfind.xlsx", buf.getvalue(),
       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
prep = A.post(f"{baseA}/prepare").json()
prep_id = (prep.get("items") or [{}])[0].get("id", "doc_x")
A.put(f"{baseA}/selection", json={"selected": [prep_id]})
A.get(f"{baseA}/extract-stream")
A.get(f"{baseA}/extract-stream")                            # a second run, so one is in history
ext_runs = A.get(f"{baseA}/extraction/runs").json().get("runs", [])
ext_run = ext_runs[-1]["run_id"] if ext_runs else "run_x"
A.get(f"{baseA}/review/stream")
chatA = A.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json().get("chat_id", "chat_x")
A.patch(f"/api/chat/sessions/{chatA}", json={"title": f"{MARK} chat"})
backupA = (A.post(f"/api/backups/case/{cliA}/{caseA}").json() or {}).get("backup_id", "bk_x")

B = client("10.1.1.2")
B.post("/api/auth/login", json={"username": "bob", "password": "bob-member-pw-1"})
advB = A.post("/api/advisors", json={"name": "Bob Adviser", "team_id": teamB}).json()["advisor_id"]
cliB = B.post("/api/clients", json={"display_name": "Bob Client", "advisor_id": advB}).json()["client_id"]
caseB = B.post(f"/api/clients/{cliB}/cases", json={"client_id": cliB, "year": "2026", "name": "B"}).json()["case_id"]
chatB = B.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json().get("chat_id", "chat_y")

check("setup: team A has a client, case, prepared file, extraction, review, chat and backup",
      all(x and not str(x).endswith("_x") for x in (cliA, caseA, chatA, backupA, prep_id)),
      (cliA, caseA, chatA, backupA, prep_id))

A_IDS = {"client_id": cliA, "case_id": caseA, "chat_id": chatA, "advisor_id": advA,
         "user_id": users["owner"], "team_id": teamA, "backup_id": backupA, "run_id": ext_run,
         "finding_id": "pp_00000000", "filename": "factfind.xlsx", "full_path": "clients"}

def _all_routes(routes):
    """Every APIRoute, however the installed FastAPI stores included routers (older
    versions copy them into app.routes; newer ones keep the router and wrap it)."""
    out = []
    for r in routes:
        if isinstance(r, APIRoute):
            out.append(r)
        elif hasattr(r, "original_router"):
            out.extend(_all_routes(r.original_router.routes))
        elif hasattr(r, "routes") and not isinstance(r, APIRoute):
            out.extend(_all_routes(getattr(r, "routes", []) or []))
    return out


ROUTES = _all_routes(app.routes)
check(f"the suite sees every route ({len(ROUTES)})", len(ROUTES) >= 100, len(ROUTES))

PUBLIC = {  # answer without a sign-in, by design (the sign-in screen and its helpers)
    "/api/build", "/api/client-error", "/api/auth/forgot/request", "/api/auth/forgot/status",
    "/api/auth/forgot/complete", "/api/legal/notice", "/api/auth/state", "/api/auth/signup",
    "/api/auth/login", "/api/auth/logout", "/api/activation/state", "/api/activation",
    "/health", "/{full_path:path}", "/api/pets/feed", "/api/pets/feed/off", "/api/pets/click",
    # The passphrase screen is in front of sign-in. status says only whether a lock is set and
    # closed; unlock and recover are protected by the passphrase or recovery key themselves.
    "/api/lock/status", "/api/lock/unlock", "/api/lock/recover",
}


def url_for(route, ids, override=None):
    path = route.path
    for p in route.dependant.path_params:
        v = (override or {}).get(p.name, ids.get(p.name, "x"))
        path = path.replace("{" + p.name + "}", urllib.parse.quote(str(v), safe=""))
        path = path.replace("{" + p.name + ":path}", urllib.parse.quote(str(v), safe="/"))
    return path


def body_fields(route):
    bf = route.body_field
    if bf is None:
        return None
    t = getattr(bf, "type_", None) or getattr(getattr(bf, "field_info", None), "annotation", None)
    fields = getattr(t, "model_fields", None)
    return dict(fields) if fields else {}


def is_form(route):
    bf = route.body_field
    return bool(bf) and "File" in type(getattr(bf, "field_info", None)).__name__ or \
        bool(bf) and type(getattr(bf, "field_info", None)).__name__ in ("Form", "File")


def minimal_body(route):
    f = body_fields(route)
    if f is None or is_form(route):
        return None
    out = {}
    for name, fi in f.items():
        if fi.is_required():
            ann = str(fi.annotation)
            out[name] = [] if "list" in ann else ({} if "dict" in ann else
                        (1 if "int" in ann else (True if "bool" in ann else "x")))
    return out


SLOW = 8          # seconds: slower than this, twice running, is a finding


def send(c, route, method, url, body=None, headers=None, params=None):
    t0 = time.perf_counter()
    kw = {"headers": headers or {}, "params": params or {}}
    if method in ("POST", "PUT", "PATCH") and body is not None:
        kw["json"] = body
    try:
        r = c.request(method, url, **kw)
    except Exception as exc:                               # noqa: BLE001
        return None, time.perf_counter() - t0, f"{type(exc).__name__}: {exc}"
    took = time.perf_counter() - t0
    if took > SLOW:
        # A Windows PC can stall for seconds on its own (antivirus, a busy disk).
        # A value that really makes a route slow does so again, so ask twice.
        t1 = time.perf_counter()
        try:
            c.request(method, url, **kw)
        except Exception as exc:                           # noqa: BLE001
            return None, time.perf_counter() - t1, f"{type(exc).__name__}: {exc}"
        took = min(took, time.perf_counter() - t1)
    return r, took, None


def judge(phase, route, method, url, r, took, err, extra=""):
    """The rules every response must keep, whatever was sent."""
    where = f"[{phase}] {method} {route.path} {extra}".strip()
    if err:
        FINDINGS.append(f"{where}: the request raised {err}")
        return
    body = r.text if r is not None else ""
    if r.status_code == 500:
        FINDINGS.append(f"{where}: 500 server error -- {body[:160]}")
    if "Traceback (most recent call last)" in body:
        FINDINGS.append(f"{where}: a Python traceback was sent to the browser")
    if took > SLOW:
        FINDINGS.append(f"{where}: took {took:.1f}s")
    ctype = r.headers.get("content-type", "")
    if "text/html" in ctype and "<script>alert(1)</script>" in body:
        FINDINGS.append(f"{where}: script reflected into a page")


# =========================================================================== #
print("\n-- 1. nobody signed in, from another PC ------------------------------")
# =========================================================================== #
before = len(FINDINGS)
anon = client("10.9.9.9")
leaks, opened = [], []
for route in ROUTES:
    for method in route.methods:
        url = url_for(route, A_IDS)
        r, took, err = send(anon, route, method, url, body=minimal_body(route))
        judge("anon", route, method, url, r, took, err)
        if r is None:
            continue
        if MARK in r.text:
            leaks.append(f"{method} {route.path}")
        if route.path not in PUBLIC and 200 <= r.status_code < 300:
            opened.append(f"{method} {route.path} -> {r.status_code}")
relicense()
check("no route returns team data to someone not signed in", not leaks, leaks)
check("no route other than the sign-in screen's answers without a sign-in", not opened, opened)
check("no crash, hang or traceback for an anonymous caller", len(FINDINGS) == before,
      FINDINGS[before:before + 8])

# =========================================================================== #
print("\n-- 2. another team, with team A's ids --------------------------------")
# =========================================================================== #
before = len(FINDINGS)
leaks, changed = [], []
for route in ROUTES:
    if route.path in ("/api/auth/logout",):
        continue
    for method in route.methods:
        url = url_for(route, A_IDS)
        for params in ({}, {"team": teamA}, {"all_teams": "true", "team": teamA}):
            r, took, err = send(B, route, method, url, body=minimal_body(route), params=params)
            judge("cross-team", route, method, url, r, took, err, json.dumps(params))
            if r is not None and MARK in r.text:
                leaks.append(f"{method} {route.path} {params}")
    if B.get("/api/auth/me").status_code != 200:            # re-sign-in if a route ended it
        B.post("/api/auth/login", json={"username": "bob", "password": "bob-member-pw-1"})
relicense()
check("a member of team B never sees team A's data, by any route", not leaks, leaks)
state = A.get(f"{baseA}").status_code, A.get(f"/api/clients/{cliA}").json().get("display_name"), \
    A.get(f"/api/chat/sessions/{chatA}").status_code, \
    [f["name"] for f in A.get(f"{baseA}/uploads").json().get("details", [])]
check("…and nothing of team A's was changed or deleted",
      state == (200, f"{MARK} Client", 200, ["factfind.xlsx"]), state)
check("no crash, hang or traceback across teams", len(FINDINGS) == before, FINDINGS[before:before + 8])

# =========================================================================== #
print("\n-- 3. hostile values in every id, query value and body field --------")
# =========================================================================== #
HOSTILE = ["..", "../../etc", "%2e%2e", ".", "con", "NUL.txt", "x" * 3000,
           "<script>alert(1)</script>", "' OR '1'='1' --", "\" ; DROP TABLE users; --",
           "😀ओ丁", "-1", "0", "99999999999999999999999", "true", "null", "{}", "C:",
           "\\\\host\\share\\x", "%00", "a" * 200 + ".pdf",
           # Names Windows cannot hold, one character at a time and inside a word, plus
           # a trailing dot and the device names (0.7.22 round 4: the single `"` in the
           # injection text above was the only one tried, and it was enough to crash
           # a delete on Windows while Linux answered 404).
           '"', "<", ">", "|", "?", "*", 'a"b', "a<b", "a>b", "a|b", "a?b", "a*b",
           "name.", "COM1", "lpt9.json", "con.zip", "Nul", "trailing "]
BODY_HOSTILE = ["", "x" * 200000, 10 ** 40, -1, None, True, [], {}, [1, 2, 3],
                {"a": {"b": {"c": [None]}}}, "<script>alert(1)</script>", "../../../x",
                "\u0000", "😀" * 500, 1.5e308]
SKIP_HOSTILE = {"/api/auth/logout"}


def _on_disk() -> set:
    """Every folder and file under the data root, as paths relative to it."""
    out = set()
    for root, dirs, files in os.walk(_TMP):
        for n in dirs + files:
            out.add(os.path.relpath(os.path.join(root, n), _TMP))
    return out


_DISK_BEFORE = _on_disk()
before = len(FINDINGS)
n_requests = 0
for route in ROUTES:
    if route.path in SKIP_HOSTILE:
        continue
    for method in route.methods:
        base_body = minimal_body(route)
        # each path parameter
        for p in route.dependant.path_params:
            for v in HOSTILE:
                url = url_for(route, A_IDS, {p.name: v})
                r, took, err = send(A, route, method, url, body=base_body)
                judge("hostile id", route, method, url, r, took, err, f"{p.name}={v[:30]!r}")
                n_requests += 1
        url = url_for(route, A_IDS)
        # each query parameter
        for q in route.dependant.query_params:
            for v in HOSTILE:
                r, took, err = send(A, route, method, url, body=base_body, params={q.name: v})
                judge("hostile query", route, method, url, r, took, err, f"{q.name}={v[:30]!r}")
                n_requests += 1
        # each body field, and bodies of the wrong shape altogether
        fields = body_fields(route)
        if fields is not None and not is_form(route) and method in ("POST", "PUT", "PATCH"):
            for name in fields:
                for v in BODY_HOSTILE:
                    body = dict(base_body or {})
                    body[name] = v
                    r, took, err = send(A, route, method, url, body=body)
                    judge("hostile body", route, method, url, r, took, err,
                          f"{name}={str(v)[:30]!r}")
                    n_requests += 1
            for whole in ([], "text", 42, None, {"unexpected": "x" * 5000}):
                r, took, err = send(A, route, method, url, body=whole)
                judge("hostile body", route, method, url, r, took, err, f"body={str(whole)[:30]!r}")
                n_requests += 1
        if A.get("/api/auth/me").status_code != 200:
            A.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"})
        relicense()
# raw garbage where the app expects JSON or files
for route in ROUTES:
    for method in route.methods & {"POST", "PUT", "PATCH"}:
        url = url_for(route, A_IDS)
        for content, ctype in ((b"{{{not json", "application/json"),
                               (b"\xff\xfe\x00garbage", "application/json"),
                               (b"--x\r\nnot multipart", "multipart/form-data; boundary=x"),
                               (b"a=" + b"b" * 10000, "application/x-www-form-urlencoded")):
            t0 = time.perf_counter()
            r = A.request(method, url, content=content, headers={"content-type": ctype})
            judge("garbage body", route, method, url, r, time.perf_counter() - t0, None, ctype)
            n_requests += 1
relicense()
print(f"       ({n_requests:,} hostile requests sent)")
check("no hostile value crashes, hangs or leaks a traceback on any route",
      len(FINDINGS) == before, "\n         ".join(FINDINGS[before:before + 12]))

# A request that is REFUSED must leave nothing behind. On Linux a folder called
# `" ; DROP TABLE users; --` is a legal name, so a route that wrote one answered
# 200 and passed every other check here -- and on Windows, where that name cannot
# exist, the very same route crashed (a 500). Looking at the disk is what shows it on
# either system. (Found on the first Windows run of 0.7.22.)
_NASTY = set(HOSTILE) - {"x" * 3000}
_NASTY_CHARS = set('"<>|?*;\'')
litter = []
for rel in sorted(_on_disk() - _DISK_BEFORE):
    for part in rel.replace("\\", "/").split("/"):
        if part in _NASTY or part.removesuffix(".json") in _NASTY or any(ch in part for ch in _NASTY_CHARS):
            litter.append(rel)
            break
check("no hostile value left a folder or file behind on disk", not litter, litter[:8])

# =========================================================================== #
print("\n-- 4 and 5. another website, another name ---------------------------")
# =========================================================================== #
if A.get("/api/auth/me").status_code != 200:
    A.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"})
csrf_open, rebind_open = [], []
for route in ROUTES:
    for method in route.methods:
        url = url_for(route, A_IDS)
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            r = A.request(method, url, json=minimal_body(route), headers={"origin": "https://evil.example"})
            if r.status_code != 403:
                csrf_open.append(f"{method} {route.path} -> {r.status_code}")
        r = A.request(method, url, headers={"host": "attacker.example.com"})
        if r.status_code != 421:
            rebind_open.append(f"{method} {route.path} -> {r.status_code}")
check("every route that changes something refuses another website", not csrf_open, csrf_open)
check("every route refuses an address this PC does not have", not rebind_open, rebind_open)

if VERBOSE or FINDINGS:
    print(f"\n-- findings ({len(FINDINGS)}) --")
    for f in FINDINGS[: (None if VERBOSE else 40)]:
        print("   ", f)

print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
