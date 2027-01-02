#!/usr/bin/env python3
"""The passphrase lock, on a firm that already has data. Sets a passphrase, uses the app the way
a person does, then reads EVERY file in the data folder and fails on anything readable: cases,
uploads, the CCM, chats, backups, logs, settings, the accounts database and the sharing files.
    python tests/lock_test.py"""
import io
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="lock-test-"))
DATA = tmp / "data"
os.environ["PP_DATA_ROOT"] = str(DATA)
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import test_activation_support                             # noqa: E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL", "PP_FIRM_NAME",
              "PP_RES_URL", "PP_ALLOWED_HOSTS"):
    os.environ.pop(stray, None)

import httpx                                               # noqa: E402
from fastapi.testclient import TestClient                  # noqa: E402
from app.main import app                                   # noqa: E402
from app.services import net, model_router, extraction as xs, readiness as rd  # noqa: E402
from app.services import adviser_share                     # noqa: E402
from app.storage import vault                              # noqa: E402

MARK = "SECRETCLIENT"
PASS = "a long enough passphrase"


def _offline(*a, **k):
    raise httpx.ConnectError("offline in lock_test")


net.post = net.get = _offline
net.client = lambda **kw: _offline()
PIC = {"subjects": [{"subject_id": "s1", "display_name": f"{MARK} Alex"}],
       "documents": [{"doc_id": "d1", "filename": "factfind.xlsx"}],
       "areas": [{"area_id": "a1", "label": "Income", "parameters": [
           {"param_id": "p1", "label": f"{MARK} salary", "value": 90000, "status": "established",
            "provenance": [{"doc_id": "d1", "page": 1, "excerpt": MARK}]}]}],
       "narratives": [], "observations": []}


def fake_stream(**kw):
    yield {"type": "delta", "text": json.dumps(PIC)}
    yield {"type": "done", "text": json.dumps(PIC), "tokens_in": 10, "tokens_out": 5}


model_router.router.stream = fake_stream
xs.comprehension_system_prompt = lambda: "test system prompt"
rd.readiness_system_prompt = lambda: "test review prompt"
rd.res_info = lambda: {"chars": 18}
rd._est_tokens_of_res.cache_clear()
import app.routers.chat as _chat                           # noqa: E402
_chat._known_model = lambda mid: True

ok = True


def check(name, good, detail=""):
    global ok
    ok &= bool(good)
    print(("ok   " if good else "FAIL ") + name + ("" if good else f"   {str(detail)[:500]}"))


def on_disk():
    """What is really in the data folder, read past the layer that turns names back."""
    out = []
    stack = [str(DATA)]
    while stack:
        folder = stack.pop()
        with vault._os["scandir"](folder) as entries:
            for e in entries:
                rel = os.path.relpath(e.path, DATA).replace("\\", "/")
                if e.is_dir():
                    stack.append(e.path)
                    out.append((rel + "/", b""))
                else:
                    out.append((rel, vault.read_raw(e.path)))
    return out


# Everything that may be in a locked data folder: nothing here says whose a file is or what it is.
ALLOWED = re.compile(r"(lock\.json|index\.enc|index\.bak|log\.enc|objects/|objects/[A-Za-z0-9]+\.enc|_tmp/|sharing/"
                     r"|sharing/team_[0-9a-f]+/(node/(state\.bin|outbox/|outbox/[0-9a-f-]+\.e8p|objects/|objects/[0-9a-f]+\.enc)?)?)")


def readable():
    """Every file that is not locked or shows client words, and every name that tells anything."""
    bad = []
    for rel, raw in on_disk():
        if not ALLOWED.fullmatch(rel):
            bad.append("name: " + rel)
        if MARK.encode() in raw:
            bad.append("words: " + rel)
        elif not rel.endswith("/") and rel != "lock.json" and not (raw.startswith(vault.MAGIC) or rel.endswith(".e8p")):
            bad.append("unlocked: " + rel)
    return bad


def xlsx(text):
    from openpyxl import Workbook
    wb = Workbook()
    wb.active["A1"] = text
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def adviser(cmd, **args):
    done = subprocess.run([str(adviser_share.helper()), str(tmp / "adviser"), cmd], input=json.dumps(args),
                          capture_output=True, text=True, check=True)
    out = json.loads(done.stdout)
    assert out["ok"], out
    return out["result"]


boot = TestClient(app)
boot.__enter__()
test_activation_support.license_this_install()
A = TestClient(app)
A.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1", "display_name": "Owner"})
team = A.get("/api/auth/me").json()["team_id"]
adv = A.post("/api/advisors", json={"name": f"{MARK} Adviser"}).json()["advisor_id"]
cli = A.post("/api/clients", json={"display_name": f"{MARK} Client", "advisor_id": adv}).json()["client_id"]
case = A.post(f"/api/clients/{cli}/cases", json={"client_id": cli, "year": "2026", "name": f"{MARK} Case"}).json()["case_id"]
base = f"/api/clients/{cli}/cases/{case}"


def work(name):
    """Upload, prepare, extract, review, chat and back up, as a person does."""
    r = A.post(f"{base}/upload", files={"files": (f"{name}.xlsx", xlsx(f"{MARK} {name}. Salary 90,000. " * 50),
               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200, r.text
    prep = A.post(f"{base}/prepare").json()
    A.put(f"{base}/selection", json={"selected": [i["id"] for i in prep.get("items", [])]})
    A.get(f"{base}/extract-stream")
    A.get(f"{base}/review/stream")
    chat = A.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    A.patch(f"/api/chat/sessions/{chat}", json={"title": f"{MARK} chat"})
    logging.getLogger("paraplanner.test").warning("worked on %s %s", MARK, name)
    r = A.post(f"/api/backups/case/{cli}/{case}")
    assert r.status_code == 200, r.text
    return prep, r.json()["backup_id"]


def download(path):
    r = A.get(path)
    assert r.status_code == 200, (path, r.status_code, r.text[:300])
    return r.content


from app.storage.repositories import CCMRepo              # noqa: E402

CCMRepo(team).save(cli, case, PIC)
prep, backup = work("factfind")
helper = adviser_share.helper()
if helper:
    invite = adviser_share.invite(team, f"{MARK} Priya", str(tmp / "store"))
    peer = adviser("join", invite=invite, name="Priya")["peer"]
    adviser_share.run(team, "sync")
    adviser("sync")
    adviser_share.run(team, "confirm", {"peer": peer})
    adviser("confirm", peer=peer)
    adviser_share.send(team, cli, case, peer=peer, documents_=["factfind.xlsx"], by="Owner")

check("before the passphrase the data is readable", readable())
status = A.get("/api/lock/status").json()
check("no passphrase yet", status == {"set": False, "locked": False, "here": True}, status)
check("a short passphrase is refused", A.post("/api/lock/setup", json={"passphrase": "short"}).status_code == 400)
check("nobody signed in can't set it", TestClient(app).post("/api/lock/setup", json={"passphrase": PASS}).status_code == 401)
r = A.post("/api/lock/setup", json={"passphrase": PASS})
check("the passphrase is set", r.status_code == 200, r.text)
recovery = r.json().get("recovery", "")
check("a recovery key is shown", len(recovery) >= 32)
check("after locking, nothing in the data folder is readable", not readable(), readable())
check("the safety copy is beside the data folder", (vault.OLD_COPY / "control.db").is_file())
check("the files with their old names are kept beside it until deleted", (vault.KEPT / "firm").is_dir())
check("the accounts survive", A.get("/api/auth/me").json().get("team_id") == team)
ccm = A.get(f"{base}/ccm")
check("the case still opens", ccm.status_code == 200 and MARK in ccm.text, ccm.text)
check("a backup from before still downloads",
      MARK.encode() in b"".join(zipfile.ZipFile(io.BytesIO(download(f"/api/backups/{backup}/download"))).read(n)
                                for n in zipfile.ZipFile(io.BytesIO(download(f"/api/backups/{backup}/download"))).namelist()
                                if n.endswith("ccm.json") or n.endswith(".json")))

prep2, backup2 = work("statement")
if helper:
    adviser_share.send(team, cli, case, peer=peer, documents_=["statement.xlsx"], by="Owner")
    adviser("sync")
    received = tmp / "from-adviser.txt"
    received.write_text(f"{MARK} from the adviser " * 100)
    adviser("send_file", peer=peer, case=case, doc="u-1", path=str(received), name="notes.txt")
    adviser_share.sync(team)
    view = adviser_share.overview(team, cli, case)
    got = view.get("received", [])
    check("a file from the adviser arrives", len(got) == 1, view)
    if got:
        adviser_share.add_received(team, cli, case, got[0]["id"], by="Owner")
files = A.get(f"{base}/files").json()
check("after more use, nothing is readable", not readable(), readable())
check("no unlocked copy is left in the temporary folder", not any(vault.TMP_DIR.rglob("*")), list(vault.TMP_DIR.rglob("*")))
check("the log is kept and readable through the app", MARK in vault.read_plain(vault.LOG_FILE).decode())
check("inside the app the names and folders are as before",
      [p.name for p in DATA.glob("*/teams/*/clients/*/cases/*/uploads/*.xlsx")].count("factfind.xlsx") == 1,
      [str(p) for p in DATA.rglob("*.xlsx")])

r = A.post(f"/api/backups/{backup2}/restore")
check("a backup restores", r.status_code < 500, r.text)
check("and the restored files are locked", not readable(), readable())

check("lock", A.post("/api/lock/lock").status_code == 200)
check("while locked the app answers nothing", A.get(f"{base}/ccm").status_code == 423)
for what, fn in (("read", lambda: (DATA / "settings.json").read_text()),
                 ("write", lambda: (DATA / "new.txt").write_text(MARK))):
    try:
        fn()
        check(f"a locked file can't be {what}", False)
    except vault.Locked:
        check(f"a locked file can't be {what}", True)
logging.getLogger("paraplanner.test").warning("while locked %s", MARK)
check("a wrong passphrase is refused", A.post("/api/lock/unlock", json={"passphrase": "not the passphrase"}).status_code == 400)
check("another computer can't unlock",
      TestClient(app, client=("10.1.1.5", 5000)).post("/api/lock/unlock", json={"passphrase": PASS}).status_code == 403)
check("unlock", A.post("/api/lock/unlock", json={"passphrase": PASS}).status_code == 200)
check("still signed in, case opens", MARK in A.get(f"{base}/ccm").text)
A.post("/api/lock/lock")
r = A.post("/api/lock/recover", json={"recovery": recovery, "passphrase": "another long passphrase"})
check("the recovery key sets a new passphrase", r.status_code == 200, r.text)
A.post("/api/lock/lock")
check("the old passphrase no longer works", A.post("/api/lock/unlock", json={"passphrase": PASS}).status_code == 400)
check("the new one does", A.post("/api/lock/unlock", json={"passphrase": "another long passphrase"}).status_code == 200)
check("at the end, nothing is readable", not readable(), readable())
# The list of names is damaged: the one from just before is used.
vault.lock()
listing = DATA / "index.enc"
listing.write_bytes(b"damaged")
r = A.post("/api/lock/unlock", json={"passphrase": "another long passphrase"})
check("with a damaged list of files the backup restores it", r.status_code == 200 and MARK in A.get(f"{base}/ccm").text, r.text)
check("and the list is whole again", listing.read_bytes().startswith(vault.MAGIC) if vault.covered(listing) else vault.read_raw(listing).startswith(vault.MAGIC))

# Data locked by the version before this one (each file locked where it was, names showing).
vault.lock()
from app.storage import lockfile                           # noqa: E402
real_layout = vault.LAYOUT


def restart_as_old():
    """Put the data folder back the way the earlier version left it."""
    new_key = lockfile.Lock(vault.LOCK_FILE).open("another long passphrase")
    index = vault.vindex.Index(DATA, new_key, vault._open, vault._os["replace"])
    index.load()

    def walk(node, parts):
        for child in node["d"].values():
            here = [*parts, child["n"]]
            target = os.path.join(DATA, *here)
            if "d" in child:
                vault._os["mkdir"](target) if not vault._path["isdir"](target) else None
                walk(child, here)
            else:
                with vault._open(target, "wb") as f:
                    f.write(lockfile.seal(new_key, index.read(here)))
    walk(index.tree, [])
    for n in ("index.enc", "index.bak"):
        vault._os["remove"](DATA / n)
    vault._sh["rmtree"](DATA / "objects")
    old_node = DATA / "firm" / "teams" / team / "adviser_share"
    if helper:
        vault._sh["move"](str(vault.SHARING_DIR / team / "node"), str(old_node / "node"))
    vault._sh["rmtree"](vault.SHARING_DIR, ignore_errors=True)
    meta = lockfile.Lock(vault.LOCK_FILE).read()
    meta.pop("layout")
    lockfile.Lock(vault.LOCK_FILE).write(meta)


vault._layout = 0
restart_as_old()
check("the old layout shows names again", any(b.startswith("name:") for b in readable()))
r = A.post("/api/lock/unlock", json={"passphrase": "another long passphrase"})
check("opening it hides the names", r.status_code == 200 and not readable(), (r.text, readable()[:5]))
check("and everything still opens", MARK in A.get(f"{base}/ccm").text)
if helper:
    check("the adviser connection came across", adviser_share.run(team, "view")["view"]["peers"][0]["status"] == "paired")
check("delete the old copies", A.delete("/api/lock/old-copy").status_code == 200 and not vault.old_copies())

# Closing the app locks it: a fresh start answers nothing until the passphrase is typed.
RESTART = """
import json, sys
import _paths
from fastapi.testclient import TestClient
from app.main import app
from app.storage import vault
with TestClient(app) as c:
    out = {"locked": c.get("/api/lock/status").json()["locked"], "before": c.get("/api/auth/me").status_code,
           "unlock": c.post("/api/lock/unlock", json={"passphrase": "another long passphrase"}).status_code}
    c.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"})
    out["ccm"] = "SECRETCLIENT" in c.get(sys.argv[1] + "/ccm").text
    print("OUT" + json.dumps(out))
"""
done = subprocess.run([sys.executable, "-c", RESTART, base], cwd=Path(__file__).parent, capture_output=True, text=True, timeout=200)
line = next((x for x in done.stdout.splitlines() if x.startswith("OUT")), "")
check("after a restart it is locked, then opens with the passphrase",
      line and json.loads(line[3:]) == {"locked": True, "before": 423, "unlock": 200, "ccm": True}, done.stdout[-500:] + done.stderr[-2000:])
check("still nothing readable", not readable(), readable())
print("passed" if ok else "FAILED")
sys.exit(0 if ok else 1)
