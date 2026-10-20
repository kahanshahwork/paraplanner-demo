"""
Backups, and deletion.

Run:  python tests/backup_test.py

THE PROMISE UNDER TEST: nothing holding client data is destroyed without a copy
being written first, and only the owner can destroy anything.

This matters because the endpoints replaced here were not merely missing a
backup — any signed-in member could permanently remove a client and every case
beneath it, with no confirmation and nothing kept.
"""
import io
import os
import tempfile
import zipfile

_TMP = tempfile.mkdtemp(prefix="ppbak-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)
import app.core.settings as _boot                     # noqa: E402
import test_activation_support                # noqa: E402
# The first team is named from the LICENCE now, not from the signup form,
# so the licensed firm name has to be the one this suite asserts against.
test_activation_support.license_this_install("Backup Firm")
for stray in ("PP_OPENROUTER_API_KEY", "PP_KIT_API_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_KIT_API_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient              # noqa: E402
from app.main import app                                # noqa: E402
from app.storage import paths                           # noqa: E402
from app.storage.repositories import CaseRepo, ClientRepo, CCMRepo  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name +
          (f"  — {detail}" if detail and not cond else ""))


with TestClient(app) as c:
    print("\n-- setup -----------------------------------------------------")
    c.post("/api/auth/signup", json={"username": "owner",
                                     "password": "owner-password-1",
                                     "display_name": "Owner",
                                     "firm_name": "Backup Firm"})
    team_id = c.get("/api/auth/teams").json()[0]["team_id"]
    m = c.post("/api/auth/users", json={"username": "member",
                                        "password": "member-password-1",
                                        "display_name": "A Member",
                                        "role": "member", "team_id": team_id})
    check("a member exists", m.status_code == 200, m.text[:160])
    member_id = (m.json() or {}).get("user_id")

    adv = c.post("/api/advisors", json={"name": "A. Adviser"}).json()
    cl = c.post("/api/clients", json={"display_name": "Jane Client",
                                      "advisor_id": adv["advisor_id"]}).json()
    cid = cl["client_id"]
    cs = c.post(f"/api/clients/{cid}/cases",
                json={"client_id": cid, "year": "2026", "name": "SoA 2026"}).json()
    case_id = cs["case_id"]
    # Real content, so a backup that silently archives nothing is visible.
    c.post(f"/api/clients/{cid}/cases/{case_id}/upload",
           files={"files": ("statement.txt", io.BytesIO(b"a client document"),
                            "text/plain")})
    CCMRepo(team_id).save(cid, case_id, {"areas": [], "client": {"name": "Jane"}})
    check("the case has an approved CCM",
          CaseRepo(team_id).get(cid, case_id).ccm_version == 1)

    print("\n-- anyone may take a backup ----------------------------------")
    mem = TestClient(app)
    mem.post("/api/auth/login", json={"username": "member",
                                      "password": "member-password-1"})
    r = mem.post(f"/api/backups/case/{cid}/{case_id}")
    check("a member can back up a case", r.status_code == 200, r.text[:200])
    man = r.json() if r.status_code == 200 else {}
    check("the backup contains files", man.get("files", 0) > 0, str(man)[:200])
    check("it records who took it", man.get("taken_by_name") == "A Member",
          str(man)[:200])
    check("it is marked manual", man.get("reason") == "manual", str(man)[:160])

    print("\n-- the archive really holds the data -------------------------")
    archive = paths.backup_archive("firm", team_id, man["backup_id"])
    check("the archive exists on disk", archive.is_file(), str(archive))
    if archive.is_file():
        with zipfile.ZipFile(archive) as z:
            names = z.namelist()
        check("it carries its own manifest", "manifest.json" in names)
        check("the uploaded document is inside",
              any("statement.txt" in n for n in names), str(names)[:200])
        check("the approved CCM is inside",
              any("current.json" in n for n in names), str(names)[:200])

    print("\n-- backups are listed with a timestamp ----------------------")
    lst = c.get("/api/backups").json()
    check("the backup is listed", len(lst.get("backups", [])) == 1, str(lst)[:200])
    first = (lst.get("backups") or [{}])[0]
    check("with a timestamp", bool(first.get("taken_at")), str(first)[:200])
    check("with a readable label", "Jane Client" in (first.get("label") or ""),
          str(first)[:200])
    check("and it is marked available", first.get("available") is True,
          str(first)[:160])

    print("\n-- backups are isolated by team ------------------------------")
    t2 = c.post("/api/auth/teams", json={"name": "Team Two"}).json()["team_id"]
    other = c.get(f"/api/backups?team={t2}").json()
    check("another team sees none of them", other.get("backups") == [],
          str(other)[:200])
    r = c.get(f"/api/backups/{man['backup_id']}/download?team={t2}")
    check("a backup id from another team does not resolve",
          r.status_code == 404, f"{r.status_code} {r.text[:120]}")

    print("\n-- only the owner may delete ---------------------------------")
    r = mem.request("DELETE", f"/api/clients/{cid}/cases/{case_id}",
                    params={"confirm": "SoA 2026"})
    check("a member cannot delete a case", r.status_code == 403, r.text[:160])
    r = mem.request("DELETE", f"/api/clients/{cid}", params={"confirm": "Jane Client"})
    check("a member cannot delete a client", r.status_code == 403, r.text[:160])
    check("and the client is still there", ClientRepo(team_id).get(cid) is not None)

    print("\n-- the name must be typed ------------------------------------")
    r = c.request("DELETE", f"/api/clients/{cid}", params={"confirm": ""})
    check("an empty confirmation is refused", r.status_code == 400, r.text[:160])
    r = c.request("DELETE", f"/api/clients/{cid}", params={"confirm": "jane client"})
    check("a near-miss is refused too", r.status_code == 400, r.text[:160])
    check("nothing was deleted", ClientRepo(team_id).get(cid) is not None)

    print("\n-- deleting takes its own backup first -----------------------")
    r = c.request("DELETE", f"/api/clients/{cid}/cases/{case_id}",
                  params={"confirm": "SoA 2026"})
    check("the owner can delete a case", r.status_code == 200, r.text[:200])
    body = r.json() if r.status_code == 200 else {}
    check("a backup came back with it", bool(body.get("backup")), str(body)[:200])
    check("marked as taken before the delete",
          (body.get("backup") or {}).get("reason") == "before-delete",
          str(body)[:200])
    check("the case is gone", CaseRepo(team_id).get(cid, case_id) is None)
    listed = c.get("/api/backups").json()["backups"]
    check("two backups now exist", len(listed) == 2,
          str([(b.get("kind"), b.get("reason"), b.get("label")) for b in listed]))

    print("\n-- two backups in the same second do not collide -------------")
    # The id was kind_label_timestamp at one-second resolution, so two
    # backups of the same item inside a second overwrote each other — a
    # backup destroying a backup.
    b1 = c.post(f"/api/backups/client/{cid}").json()
    b2 = c.post(f"/api/backups/client/{cid}").json()
    check("the two ids differ", b1["backup_id"] != b2["backup_id"],
          f'{b1["backup_id"]} vs {b2["backup_id"]}')
    check("both archives exist",
          paths.backup_archive("firm", team_id, b1["backup_id"]).is_file() and
          paths.backup_archive("firm", team_id, b2["backup_id"]).is_file())

    print("\n-- and it can be restored ------------------------------------")
    pre_delete = body["backup"]["backup_id"]
    r = c.post(f"/api/backups/{pre_delete}/restore")
    check("the deleted case restores", r.status_code == 200, r.text[:200])
    back = CaseRepo(team_id).get(cid, case_id)
    check("the case record is back", back is not None)
    check("with its approved CCM intact", back and back.ccm_version == 1,
          f"ccm_version={back.ccm_version if back else 'MISSING'}")
    check("and its document",
          (paths.case_uploads("firm", team_id, cid, case_id) /
           "statement.txt").is_file())

    print("\n-- restoring over live data is refused -----------------------")
    r = c.post(f"/api/backups/{pre_delete}/restore")
    check("a second restore is refused, not merged", r.status_code == 409,
          f"{r.status_code} {r.text[:160]}")

    print("\n-- a team with members cannot be deleted ---------------------")
    # The confirm string is read from the team rather than written here. It used
    # to be the firm's name, because signup named the first team after the firm;
    # it is now the owner's name, because the first team is the owner's own. A
    # hardcoded name silently turns this into a test of the wrong refusal — it
    # was failing on "type the name exactly" rather than on "it has members".
    _teams = c.get("/api/auth/teams").json()
    _name = next((t["name"] for t in _teams if t["team_id"] == team_id), "")
    r = c.request("DELETE", f"/api/teams/{team_id}", params={"confirm": _name})
    check("deleting a populated team is refused", r.status_code == 409, r.text[:200])
    check("the message names the members", "A Member" in r.text, r.text[:200])

    print("\n-- deleting a member keeps a record --------------------------")
    r = c.request("DELETE", f"/api/users/{member_id}", params={"confirm": "A Member"})
    check("the owner can remove a member", r.status_code == 200, r.text[:200])
    bk = (r.json() or {}).get("backup") or {}
    check("their record was backed up", bool(bk.get("backup_id")), str(bk)[:200])
    if bk:
        arch = paths.backup_archive("firm", team_id, bk["backup_id"])
        with zipfile.ZipFile(arch) as z:
            payload = z.read("records.json").decode()
        check("the archive holds no password hash",
              "password" not in payload.lower(), payload[:200])

    print("\n-- an owner cannot delete themselves -------------------------")
    me = c.get("/api/auth/me").json()
    r = c.request("DELETE", f"/api/users/{me['user_id']}", params={"confirm": "Owner"})
    check("self-deletion is refused", r.status_code == 400, r.text[:160])

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
raise SystemExit(1 if FAIL else 0)
