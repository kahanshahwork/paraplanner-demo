#!/usr/bin/env python3
"""A case shared with an adviser: only what is sent goes, the CCM goes by itself only when switched on, answers land on the right question,
dropped files wait to be added. Needs the sharing program (backend/bin, or
PARAIQ_SHARE_HELPER); skips without it.  python tests/adviser_share_test.py"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import _paths  # noqa: F401
tmp = Path(tempfile.mkdtemp(prefix="share-test-"))
os.environ["PP_DATA_ROOT"] = str(tmp / "data")

from app.core.config import DEFAULT_FIRM                                   # noqa: E402
from app.models.domain import CaseCreate, ClientCreate                     # noqa: E402
from app.services import adviser_share as share, question_list             # noqa: E402
from app.storage import disk, paths                                        # noqa: E402
from app.storage.repositories import CCMRepo, CaseRepo, ClientRepo         # noqa: E402

if not share.helper():
    print("skipped: the sharing program isn't here")
    sys.exit(0)

ok = True


def check(name, got, want=True):
    global ok
    ok &= got == want
    print(("ok   " if got == want else f"FAIL got {got!r} want {want!r}: ") + name)


def adviser(cmd, **args):
    done = subprocess.run([str(share.helper()), str(tmp / "adviser"), cmd], input=json.dumps(args),
                          capture_output=True, text=True, check=True)
    out = json.loads(done.stdout)
    assert out["ok"], out
    return out["result"]


LONG = "Confirm the balance of the super account " * 12
team = "t1"
client = ClientRepo(team).create(ClientCreate(advisor_id="a1", display_name="Dummy Client"))
case = CaseRepo(team).create(CaseCreate(client_id=client.client_id, year="2026", name="Dummy case"))
ids = (team, client.client_id, case.case_id)
disk.write_json(paths.review_file(DEFAULT_FIRM, *ids), {
    "generated_at": "2026-01-01T00:00:00+00:00",
    "findings": [
        {"finding_id": "f1", "title": "Balance", "status": "open", "severity": "blocking", "query": LONG},
        {"finding_id": "f2", "title": "Private", "status": "open", "query": "Not for the adviser"},
    ]})
up = paths.case_uploads(DEFAULT_FIRM, *ids)
up.mkdir(parents=True, exist_ok=True)
(up / "statement.txt").write_text("dummy statement")
(up / "secret.txt").write_text("not ticked")

store = str(tmp / "store")
invite = share.invite(team, "Priya", store)
peer = adviser("join", invite=invite, name="Priya")["peer"]
share.run(team, "sync")
a = adviser("sync")["view"]
mine = share.run(team, "view")["view"]["peers"][0]
check("both screens show the same code", a["peers"][0]["code"], mine["code"])
share.run(team, "confirm", {"peer": peer})
adviser("confirm", peer=peer)

listed = share.queries(*ids)
balance = next(q for q in listed if q["title"] == "Balance")
other = next(q for q in listed if q["title"] == "Private")


def got():
    share.run(team, "sync")
    cases = adviser("sync")["view"]["cases"]
    return cases[0] if cases else None


share.run(team, "sync")
check("nothing goes by itself", got(), None)

share.send(*ids, peer=peer, queries_=[balance["id"]], by="Tester")
c = got()
check("only the sent question goes", [q["id"] for q in c["case"]["queries"]], [balance["id"]])
check("its id is longer than the old limit", len(balance["id"]) > 200)
rv = c["case"]["review"]
check("with the review's own card for it, and no other", [f["qids"] for f in rv["findings"]], [[balance["id"]]])
check("no documents went with it", c["files"], [])
share.send(*ids, documents_=["statement.txt"], by="Tester")
c = got()
check("only the sent document goes", [f["name"] for f in c["files"]], ["statement.txt"])
check("the question sent earlier is still there", len(c["case"]["queries"]), 1)
check("nothing about the other one is in the copy", "Not for the adviser" in json.dumps(c), False)

# the CCM: nothing until the switch is on, then the current one, then each new approval
ccm = {"subjects": [{"subject_id": "s1", "display_name": "Dummy Client", "role": "client"}],
       "areas": [{"area_id": "super", "label": "Super", "parameters": [
           {"label": "Balance", "value": 250000, "unit": "AUD", "status": "established"}]}],
       "narratives": [{"kind": "note", "statement": "INTERNAL NOTE"}, {"kind": "goal", "statement": "Retire at 65"}]}
repo = CCMRepo(team)
repo.save(client.client_id, case.case_id, ccm)
share.run(team, "sync")
share.sync(team)
check("an approval sends nothing while the switch is off", len(got()["files"]), 1)


def ccm_sent():
    f = next(f for f in got()["files"] if f["doc"] == "d-ccm")
    return json.loads(Path(f["path"]).read_text(encoding="utf-8"))


share.set_auto(*ids, peer=peer, ccm=True, by="Tester")
sent = ccm_sent()
check("turning it on sends the current CCM", sent["version"], 1)
check("whole, as the page here shows it", [n["statement"] for n in sent["ccm"]["narratives"]], ["INTERNAL NOTE", "Retire at 65"])
repo.save(client.client_id, case.case_id, ccm)
share.sync(team)
check("a new approval goes by itself and replaces it", ccm_sent()["version"], 2)
check("one CCM, not two", sorted(f["doc"] == "d-ccm" for f in got()["files"]), [False, True])

adviser("answer", peer=peer, case=case.case_id, query=balance["id"], answer="About $250,000")
adviser("answer", peer=peer, case=case.case_id, query=other["id"], answer="never sent to me")
drop = tmp / "payslip.txt"
drop.write_text("dummy payslip")
adviser("send_file", peer=peer, case=case.case_id, doc="u-1", path=str(drop))
share.sync(team)
now = {q["title"]: q["answer"] for q in share.queries(*ids)}
check("the answer is on the case's own query list", now["Balance"], "About $250,000")
check("an answer to an unsent question is ignored", now["Private"], "")
received = share.record(*ids)["received"]
check("the dropped file waits", [f["name"] for f in received], ["payslip.txt"])
check("and is not yet a case document", (up / "payslip.txt").exists(), False)
share.add_received(*ids, received[0]["id"], by="Tester")
check("until someone adds it", (up / "payslip.txt").read_text(), "dummy payslip")

share.stop(*ids, by="Tester")
check("stopping removes it from their app", got(), None)
check("and switches automatic sending off", share.record(*ids)["auto_ccm"], False)

# The CCM on demand, and a written SoA with only the questions that were sent.
from app.services import drafting                                          # noqa: E402
made = drafting.create(team, client.client_id, case.case_id, kind="soa", instructions="", chat_ids=[],
                       use_plan=False, by="Tester", user_id="u1")
made.update(state="done", document="# Advice\n\nRoll over the fund.", issues=[])
drafting._save(team, made)
CCMRepo(team).save(client.client_id, case.case_id, {"areas": []}) if hasattr(CCMRepo, "save") else None
share.send(*ids, peer=peer, drafts_=[made["draft_id"]], by="Tester")
got()
held = next(c for c in adviser("view")["view"]["cases"] if c["case"]["id"] == case.case_id)
soa = next(f for f in held["files"] if f["doc"].startswith("d-adv-"))
check("the SoA arrives", (soa["name"].startswith("Statement of Advice "), "Roll over" in Path(soa["path"]).read_text()), (True, True))
check("the Sharing screen offers it", [d["kind"] for d in share.overview(*ids)["drafts"]], ["soa"])

# Removing an adviser lets go of their cases, and a case left pointing at one recovers.
share.send(*ids, peer=peer, queries_=[balance["id"]], by="Tester")
share.remove_adviser(team, peer, by="Tester")
check("removing an adviser stops sharing their cases", (share.record(*ids)["enabled"], share.record(*ids)["peer"]), (False, ""))
rec = share.record(*ids)
rec.update(enabled=True, peer=peer, auto_ccm=True)          # as an earlier version left it
share._save(*ids, rec)
check("a case stuck on a removed adviser lets go when opened", share.overview(*ids)["share"]["enabled"], False)
check("and it says why", "removed" in share.record(*ids)["activity"][-1]["text"])
again = share.invite(team, "Noor", store)
peer = adviser("join", invite=again, name="Noor")["peer"]
share.run(team, "sync")
adviser("sync")
share.run(team, "confirm", {"peer": peer})
adviser("confirm", peer=peer)
rec = share.record(*ids)
rec.update(enabled=True, peer="0" * 32)
share._save(*ids, rec)
share.send(*ids, peer=peer, queries_=[balance["id"]], by="Tester")
check("and can be sent to the new adviser", share.record(*ids)["peer"], peer)
row = next(c for c in share.hub(team)["cases"] if c["case_id"] == case.case_id)
check("the Sharing page lists the case and who has it", (row["client"], row["adviser"]), ("Dummy Client", "Noor"))

# Cloudflare: the four boxes become the bucket the invite points at (a stand-in here).
sys.path.insert(0, str(Path(share.helper()).resolve().parents[2] / "tests"))
try:
    import fake_r2
except ImportError:
    fake_r2 = None                                  # an older sharing program folder
if fake_r2:
    bucket, _ = fake_r2.start()
    cloud = {"endpoint": f"http://127.0.0.1:{bucket.server_port}/{fake_r2.BUCKET}", "bucket": fake_r2.BUCKET,
             "key_id": fake_r2.KEY_ID, "secret": fake_r2.SECRET}
    try:
        share.invite(team, "Sam", "", {**cloud, "secret": ""})
        check("a missing Cloudflare box is refused", False)
    except share.ShareError:
        check("a missing Cloudflare box is refused", True)
    share.invite(team, "Sam", "", cloud)
    check("the invite reached the bucket signed correctly", bucket.refused, 0)
    kept = disk.read_json(share._home(team) / "settings.json", default={})
    check("only the test folder is remembered, never the key", kept, {"store": store})

print("all passed" if ok else "FAILED")
sys.exit(0 if ok else 1)
