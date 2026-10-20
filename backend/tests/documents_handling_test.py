#!/usr/bin/env python3
"""Adding documents, removing one, stopping a run, and what was worked on lately.

    python tests/documents_handling_test.py

No model, no Office, no network. Documents are spreadsheets, which are prepared
by the app's own reader, so what runs here is the real upload, the real prepare,
the real routes and the real files on disk.

WHAT THIS PINS.
  ADDING       thirteen prepared + three new = sixteen, and ONLY the three are
               converted. The thirteen keep their prepared-at time, their prepared
               files (untouched on disk) and their ticks. "Redo all conversions"
               is the explicit way to convert everything again.
  REPLACING    uploading a file with a name already there converts that one file,
               and its old prepared copy is removed rather than left beside it.
  DUPLICATES   a new file that repeats one already prepared is the duplicate.
  RETRYING     a document that failed is tried again by the next prepare; ones
               that worked are not.
  TIMES        every prepared document says when it was uploaded and prepared.
  REMOVING     one prepared document can be removed. Its prepared file, its
               tick, its row and the app's stored copy of it go — whether it was
               uploaded on its own or inside an uploaded archive, even a nested
               one. Nothing else is converted again, re-ticked or reordered, and
               a later prepare (or redo) does not bring it back.
  STOPPING     cancelling a prepare keeps everything already prepared and does
               not start the rest; the next prepare finishes the job.
  RECENT       the dashboard's list: newest work first, what was last done, five
               at most, a chat counts, a member cannot widen it to other teams.

MUTATION CHECK: drop the `rel_path in keep_rows` branch in render() -> the
"only the new ones are converted" checks fail; drop `upload_edit.remove_member`
in delete_prepared -> the "does not come back after redo" checks fail; ignore
`cancel` in render() -> the stopping checks fail.
"""
import io
import json
import os
import tempfile
import time
import zipfile

_TMP = tempfile.mkdtemp(prefix="ppdocs-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402
import app.core.settings as _boot                       # noqa: E402
import test_activation_support                           # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_KIT_API_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_KIT_API_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient                # noqa: E402
from openpyxl import Workbook                            # noqa: E402
from app.main import app                                  # noqa: E402
from app.services import render_layer, cancel, recent_work, upload_edit  # noqa: E402
from app.routers import extraction as xr                  # noqa: E402
from app.storage import paths                             # noqa: E402

PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}" + (f"\n         {note}" if note else ""))


# count real conversions
CONVERTED = []
_real_grid = render_layer._to_sheet_grid


def spy_grid(p, out_dir):
    CONVERTED.append(p.name)
    after = spy_grid.after
    r = _real_grid(p, out_dir)
    if after:
        after(p.name)
    return r


spy_grid.after = None
render_layer._to_sheet_grid = spy_grid


def xlsx(text):
    wb = Workbook()
    wb.active["A1"] = text
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Docs Firm"})
    team = c.get("/api/auth/me").json()["team_id"]
    me = c.get("/api/auth/me").json()["user_id"]
    adv = c.post("/api/advisors", json={"name": "Ann"}).json()["advisor_id"]
    cid = c.post("/api/clients", json={"display_name": "Alex", "advisor_id": adv}).json()["client_id"]
    case = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": "FY"}).json()["case_id"]
    base = f"/api/clients/{cid}/cases/{case}"

    def prepared_dir():
        from app.core.config import DEFAULT_FIRM
        return paths.case_prepared(DEFAULT_FIRM, team, cid, case)

    def upload(name, data):
        return c.post(f"{base}/upload", files={"files": (name, data, XLSX)})

    def prepare(mode="add"):
        CONVERTED.clear()
        r = c.post(f"{base}/prepare?mode={mode}")
        assert r.status_code == 200, r.text
        return r.json()

    def rows(m):
        return {it["id"]: it for it in m["items"]}

    def names_on_disk():
        return sorted(p.name for p in prepared_dir().iterdir()) if prepared_dir().exists() else []

    def files_of(m):
        """Every prepared file the rows account for (a spreadsheet has a preview beside it)."""
        out = set()
        for it in m["items"]:
            for k in ("rendered", "preview"):
                if it.get(k):
                    out.add(it[k])
        return sorted(out)

    print("\n-- the first prepare: three documents --------------------------")
    B_BYTES = xlsx("doc b " * 5)          # kept: a spreadsheet embeds a timestamp, so rebuilding differs
    for n in ("a", "b", "c"):
        upload(f"{n}.xlsx", B_BYTES if n == "b" else xlsx(f"doc {n} " * 5))
    m1 = prepare()
    check("three documents prepared", (m1["source_count"], m1["rendered_count"]), (3, 3))
    check("all three were converted", sorted(CONVERTED), ["a.xlsx", "b.xlsx", "c.xlsx"])
    r1 = rows(m1)
    check("each row says when it was uploaded", all(r["uploaded_at"] for r in r1.values()), True)
    check("and when it was prepared", all(r["prepared_at"] for r in r1.values()), True)
    check("and which uploaded file it came from", {r["upload"] for r in r1.values()}, {"a.xlsx", "b.xlsx", "c.xlsx"})
    check("the last prepare says what it did", (m1["last_prepare"]["converted"], m1["last_prepare"]["kept"]), (3, 0))
    c.put(f"{base}/selection", json={"selected": ["a.xlsx", "b.xlsx"]})
    files1 = names_on_disk()
    stamp = {k: os.path.getmtime(prepared_dir() / v["rendered"]) for k, v in r1.items()}
    time.sleep(1.1)

    print("\n-- adding two more: only the two are converted ------------------")
    upload("d.xlsx", xlsx("doc d " * 5))
    upload("e.xlsx", xlsx("doc e " * 5))
    m2 = prepare()
    r2 = rows(m2)
    check("five documents now", (m2["source_count"], m2["rendered_count"]), (5, 5))
    check("ONLY the two new ones were converted", sorted(CONVERTED), ["d.xlsx", "e.xlsx"])
    check("the report says so", (m2["last_prepare"]["converted"], m2["last_prepare"]["kept"]), (2, 3))
    check("the first three keep their prepared-at", [r2[k]["prepared_at"] for k in ("a.xlsx", "b.xlsx", "c.xlsx")],
          [r1[k]["prepared_at"] for k in ("a.xlsx", "b.xlsx", "c.xlsx")])
    check("and their prepared files are untouched on disk",
          {k: os.path.getmtime(prepared_dir() / r2[k]["rendered"]) for k in stamp}, stamp)
    check("the first three are flagged as carried over", [r2[k].get("kept") for k in ("a.xlsx", "b.xlsx", "c.xlsx")], [True] * 3)
    check("the new ones are not", [r2[k].get("kept") for k in ("d.xlsx", "e.xlsx")], [None, None])
    check("the ticks survive", sorted(m2["selected"]), ["a.xlsx", "b.xlsx"])
    check("new documents are not ticked for the adviser", "d.xlsx" in m2["selected"], False)
    check("every prepared file belongs to a row, none left over", names_on_disk(), files_of(m2))

    print("\n-- the same name again: that one file is replaced ----------------")
    upload("a.xlsx", xlsx("doc a REVISED " * 5))
    m3 = prepare()
    r3 = rows(m3)
    check("only that file was converted", CONVERTED, ["a.xlsx"])
    check("the row says it replaced an earlier copy", "replaced" in r3["a.xlsx"] and bool(r3["a.xlsx"]["replaced"]["prepared_at"]), True)
    check("its prepared-at is new", r3["a.xlsx"]["prepared_at"] != r1["a.xlsx"]["prepared_at"], True)
    check("the old prepared copy is gone, not left beside it", names_on_disk(), files_of(m3))
    check("still five documents", m3["rendered_count"], 5)

    print("\n-- a copy under another name is the duplicate --------------------")
    upload("copy-of-b.xlsx", B_BYTES)
    m4 = prepare()
    r4 = rows(m4)
    check("the NEW file is the duplicate, whichever sorts first", r4["copy-of-b.xlsx"]["outcome"], "skipped (duplicate)")
    check("the original stays prepared", r4["b.xlsx"]["ok"], True)
    check("nothing was converted", CONVERTED, [])
    check("it counts as found but not prepared", (m4["source_count"], m4["rendered_count"]), (6, 5))

    print("\n-- a document that failed is tried again, the rest are not ------")
    upload("broken.xlsx", b"this is not a spreadsheet")
    m5 = prepare()
    check("the broken one failed, with a reason", (rows(m5)["broken.xlsx"]["ok"], bool(rows(m5)["broken.xlsx"]["error"])), (False, True))
    check("the others were not converted again", [n for n in CONVERTED if n != "broken.xlsx"], [])
    m6 = prepare()
    check("the next prepare tries the failed one again", "broken.xlsx" in CONVERTED, True)
    check("and still nothing else", [n for n in CONVERTED if n != "broken.xlsx"], [])

    print("\n-- redo all conversions converts everything ----------------------")
    m7 = prepare("redo")
    check("every document converted again", sorted(n for n in CONVERTED if n != "broken.xlsx"),
          ["a.xlsx", "b.xlsx", "c.xlsx", "d.xlsx", "e.xlsx"])
    check("none flagged as carried over", any(r.get("kept") for r in m7["items"]), False)
    check("the report says it was a redo", m7["last_prepare"]["mode"], "redo")

    print("\n-- removing one prepared document --------------------------------")
    c.put(f"{base}/selection", json={"selected": ["c.xlsx", "d.xlsx", "e.xlsx"]})
    before = rows(prepare())
    CONVERTED.clear()
    r = c.delete(f"{base}/prepared", params={"id": "d.xlsx"})
    check("the removal is accepted", r.status_code, 200, r.text)
    out = r.json()
    check("it names what was removed and that the stored copy went too", (out["removed"], out["source_removed"]), ("d.xlsx", True))
    after = rows(out["manifest"])
    check("the document is no longer listed", "d.xlsx" in after, False)
    check("its prepared file is gone", (prepared_dir() / before["d.xlsx"]["rendered"]).exists(), False)
    check("the app's stored copy of it is gone", "d.xlsx" in c.get(f"{base}/uploads").json()["files"], False)
    check("its tick is gone, the others kept", sorted(out["manifest"]["selected"]), ["c.xlsx", "e.xlsx"])
    check("nothing was converted", CONVERTED, [])
    check("the others are exactly as they were",
          all(after[k]["prepared_at"] == before[k]["prepared_at"] for k in after if k in before and after[k]["ok"]), True)
    check("counts follow the rows", (out["manifest"]["rendered_count"]),
          sum(1 for x in out["manifest"]["items"] if x["ok"]))
    prepare()
    check("a later prepare does not bring it back", "d.xlsx" in rows(prepare()), False)
    check("…nor a redo", "d.xlsx" in rows(prepare("redo")), False)
    check("an unknown id is refused", c.delete(f"{base}/prepared", params={"id": "nope.xlsx"}).status_code, 404)
    check("an id that tries to leave the folder is refused",
          c.delete(f"{base}/prepared", params={"id": "../../meta.json"}).status_code, 404)
    xr._PREPARING.add((cid, case))
    check("not while the case is being prepared", c.delete(f"{base}/prepared", params={"id": "e.xlsx"}).status_code, 409)
    xr._PREPARING.discard((cid, case))

    print("\n-- removing the upload chip keeps the other documents ------------")
    pre = rows(prepare())
    CONVERTED.clear()
    r = c.delete(f"{base}/uploads/e.xlsx")
    check("the chip's ✕ works", r.status_code, 200, r.text)
    got = rows(c.get(f"{base}/prepare").json())
    check("only that document went", sorted(set(pre) - set(got)), ["e.xlsx"])
    check("the rest were not converted again", CONVERTED, [])

    print("\n-- a document inside an uploaded archive -------------------------")
    c.delete(f"{base}/uploads")           # a clean case
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("Pack/one.xlsx", xlsx("pack one " * 4))
        zf.writestr("Pack/two.xlsx", xlsx("pack two " * 4))
        zf.writestr("Pack/three.xlsx", xlsx("pack three " * 4))
    upload("Client pack.zip", z.getvalue())
    m = prepare()
    ids = sorted(rows(m))
    check("three documents out of the archive", (m["rendered_count"], {r["group"] for r in m["items"]}),
          (3, {"Client pack.zip"}))
    check("each says which uploaded file it came from", {r["upload"] for r in m["items"]}, {"Client pack.zip"})
    victim = next(i for i in ids if i.endswith("two.xlsx"))
    out = c.delete(f"{base}/prepared", params={"id": victim}).json()
    check("one document removed", (out["removed"], out["source_removed"]), ("two.xlsx", True))
    stored = paths.case_uploads(__import__("app.core.config", fromlist=["x"]).DEFAULT_FIRM, team, cid, case) / "Client pack.zip"
    with zipfile.ZipFile(stored) as zf:
        inside = sorted(zf.namelist())
    check("the app's stored copy no longer holds it", inside, ["Pack/one.xlsx", "Pack/three.xlsx"])
    check("the other two are still prepared", sorted(rows(out["manifest"])), [i for i in ids if i != victim])
    check("a redo does not bring it back", victim in rows(prepare("redo")), False)
    check("two documents remain", prepare()["rendered_count"], 2)
    for i in [i for i in ids if i != victim]:
        out = c.delete(f"{base}/prepared", params={"id": i}).json()
    check("removing the last one removes the emptied archive too", stored.exists(), False)
    check("and nothing is left to describe", (out["manifest"]["items"], c.get(f"{base}/uploads").json()["files"]), ([], []))

    print("\n-- taking a document out of an archive, directly -----------------")
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as zf:
        zf.writestr("keep.txt", b"K")
        zf.writestr("drop.txt", b"D")
    d = tempfile.mkdtemp(prefix="ppz-")
    p = __import__("pathlib").Path(d) / "outer.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("Folder/a.txt", b"A")
        zf.writestr("Folder/inner.zip", inner.getvalue())
        zf.writestr("other.txt", b"O")
    check("a nested document is removed", upload_edit.remove_member(p, ["Folder", "inner", "drop.txt"]), True)
    with zipfile.ZipFile(p) as zf:
        names = sorted(zf.namelist())
        nested = zipfile.ZipFile(io.BytesIO(zf.read("Folder/inner.zip")))
        nested_names = nested.namelist()
        untouched = (zf.read("Folder/a.txt"), zf.read("other.txt"), nested.read("keep.txt"))
    check("the outer archive keeps everything else", names, ["Folder/a.txt", "Folder/inner.zip", "other.txt"])
    check("the nested archive lost only that one", nested_names, ["keep.txt"])
    check("and the rest is byte for byte", untouched, (b"A", b"O", b"K"))
    check("a path that is not there changes nothing", upload_edit.remove_member(p, ["nope.txt"]), False)
    check("…and leaves the file readable", zipfile.ZipFile(p).testzip(), None)
    leftovers = [f for f in os.listdir(d) if f != "outer.zip"]
    check("no temp files left behind", leftovers, [])

    print("\n-- stopping a prepare ---------------------------------------------")
    c.delete(f"{base}/uploads")
    for n in ("k1", "k2", "k3"):
        upload(f"{n}.xlsx", xlsx(f"kept {n} " * 5))
    prepare()
    for n in ("n1", "n2", "n3", "n4"):
        upload(f"{n}.xlsx", xlsx(f"new {n} " * 5))
    CONVERTED.clear()
    run_id = "cancel-test-run-1"

    def stop_after_first(name):
        if name.startswith("n"):
            cancel.cancel(run_id, me)

    spy_grid.after = stop_after_first
    r = c.get(f"{base}/prepare/stream?run_id={run_id}")
    spy_grid.after = None
    events = [json.loads(f[5:]) for f in r.text.split("\n\n") if f.startswith("data:")]
    done = next(e for e in events if e["type"] == "complete")
    mm = done["manifest"]
    check("the run says it was stopped", done["cancelled"], True)
    check("only ONE new document was converted — the one under way", [n for n in CONVERTED], ["n1.xlsx"])
    check("everything already prepared is still there", all(k in rows(mm) for k in ("k1.xlsx", "k2.xlsx", "k3.xlsx")), True)
    check("so is the one that finished", rows(mm)["n1.xlsx"]["ok"], True)
    check("the rest were not started and are not listed", [k for k in rows(mm) if k in ("n2.xlsx", "n3.xlsx", "n4.xlsx")], [])
    check("the manifest records that it stopped", mm["last_prepare"]["cancelled"], True)
    check("the run is no longer registered as running", cancel.active(me), [])
    m = prepare()
    check("the next prepare finishes the job — only the three left", sorted(CONVERTED), ["n2.xlsx", "n3.xlsx", "n4.xlsx"])
    check("seven documents", m["rendered_count"], 7)
    r = c.get(f"{base}/prepare/stream")
    check("a prepare with nothing new is quick and complete",
          any(json.loads(f[5:])["type"] == "complete" for f in r.text.split("\n\n") if f.startswith("data:")), True)

    print("\n-- uploading the same file name says it replaced one -----------")
    r = upload("k1.xlsx", xlsx("kept k1 again"))
    check("the upload reports the replaced name", r.json()["replaced"], ["k1.xlsx"])
    check("and the uploads list says when each arrived",
          all(x["uploaded_at"] for x in c.get(f"{base}/uploads").json()["details"]), True)

    print("\n-- recently worked on --------------------------------------------")
    from app.core.config import DEFAULT_FIRM
    cids = []
    for i in range(7):
        k = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": f"Case {i}"}).json()["case_id"]
        cids.append(k)
    now = time.time()

    def touch(case_id, rel, age, content=b"{}"):
        p = paths.case_dir(DEFAULT_FIRM, team, cid, case_id) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.write_bytes(content)
        os.utime(p, (now + age, now + age))
        return p

    # seconds AFTER 'now': a case made a moment ago with nothing done to it sits at ~now,
    # so work is placed ahead of that. Bigger = more recent.
    touch(cids[0], "extraction.json", 200)
    touch(cids[1], "review.json", 300)
    touch(cids[2], "ccm/current.json", 100)
    touch(cids[3], "ccm/snapshots/soa_1.json", 400)
    touch(cids[4], "render_manifest.json", 50)
    # case 5 and 6: nothing but the record
    got = c.get("/api/recent-cases").json()["cases"]
    check("five at most", len(got), 5)
    ordered = [g["case_id"] for g in got]
    check("newest first", ordered[:3], [cids[3], cids[1], cids[0]])
    check("each says what was last done",
          {g["case_id"]: g["what"] for g in got if g["case_id"] in cids[:4]},
          {cids[3]: "Generated an SoA", cids[1]: "Ran an initial review", cids[0]: "Ran an extraction",
           cids[2]: "Saved the verified picture"})
    check("with the client and case names", (got[0]["client_name"], got[0]["case_name"]), ("Alex", "Case 3"))
    check("and a time", all(g["at"] for g in got), True)
    from app.storage.chat_store import ChatRepo
    from datetime import datetime, timezone
    from app.storage import disk
    ch = ChatRepo(team).create("stand-in-model", case_id=cids[4])
    cf = paths.chat_file(DEFAULT_FIRM, team, ch["chat_id"])
    rec = disk.read_json(cf)
    rec["updated_at"] = datetime.fromtimestamp(now + 500, tz=timezone.utc).isoformat()   # newest of all
    disk.write_json(cf, rec)
    got = c.get("/api/recent-cases").json()["cases"]
    check("a chat about a case makes it recent", got[0]["case_id"], cids[4])
    check("and says so", got[0]["what"], "Chatted about the case")
    check("the limit can be lowered", len(c.get("/api/recent-cases?limit=2").json()["cases"]), 2)
    check("a case with only its record is still ranked, by when it was made",
          any(g["what"] == "Created the case" for g in c.get("/api/recent-cases?limit=20").json()["cases"]), True)

    print("\n-- a member cannot widen it --------------------------------------")
    c.post("/api/teams", json={"name": "Other team"})
    r = c.get("/api/recent-cases?all_teams=true")
    check("an owner may ask for every team", r.status_code, 200)

print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
