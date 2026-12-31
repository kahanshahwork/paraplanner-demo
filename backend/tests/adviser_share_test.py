#!/usr/bin/env python3
"""A case shared with an adviser: only what is ticked goes, answers land on the right question,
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
from app.storage.repositories import CaseRepo, ClientRepo                  # noqa: E402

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


team = "t1"
client = ClientRepo(team).create(ClientCreate(advisor_id="a1", display_name="Dummy Client"))
case = CaseRepo(team).create(CaseCreate(client_id=client.client_id, year="2026", name="Dummy case"))
ids = (team, client.client_id, case.case_id)
disk.write_json(paths.review_file(DEFAULT_FIRM, *ids), {
    "generated_at": "2026-01-01T00:00:00+00:00",
    "findings": [
        {"finding_id": "f1", "title": "Balance", "status": "open", "severity": "blocking", "query": "Confirm the balance"},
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
share.configure(*ids, enabled=True, peer=peer, queries_=[], documents_=[], progress=False, by="Tester")
a = adviser("sync")["view"]
check("opening the space shares nothing", (a["cases"][0]["case"]["queries"], a["cases"][0]["files"]), ([], []))

share.configure(*ids, enabled=True, peer=peer, queries_=[balance["id"]], documents_=["statement.txt"],
                progress=True, by="Tester")
a = adviser("sync")["view"]["cases"][0]
check("only the ticked query goes", [q["title"] for q in a["case"]["queries"]], ["Balance"])
check("only the ticked document goes", [f["name"] for f in a["files"]], ["statement.txt"])
check("nothing about the other one is in the copy", "Not for the adviser" in json.dumps(a), False)

adviser("answer", peer=peer, case=case.case_id, query=balance["id"], answer="It is $10")
adviser("answer", peer=peer, case=case.case_id, query=other["id"], answer="should be ignored")
(tmp / "drop.pdf").write_bytes(b"%PDF dummy")
adviser("send_file", peer=peer, case=case.case_id, doc="u-1", path=str(tmp / "drop.pdf"), name="drop.pdf")
check("no problems collecting", share.sync(team)["problems"], [])
now = {q["title"]: q["answer"] for q in share.queries(*ids)}
check("the answer is on the case's own query list", now, {"Balance": "It is $10", "Private": ""})
view = share.overview(*ids)
check("the dropped file waits", [f["name"] for f in view["received"]], ["drop.pdf"])
check("and is not yet a case document", (up / "drop.pdf").exists(), False)
share.add_received(*ids, view["received"][0]["id"], by="Tester")
check("until someone adds it", (up / "drop.pdf").read_bytes(), b"%PDF dummy")
a = adviser("sync")["view"]["cases"][0]
check("the adviser sees the answer too", a["case"]["queries"][0]["answer"], "It is $10")

share.configure(*ids, enabled=False, peer="", queries_=[], documents_=[], progress=False, by="Tester")
check("stopping removes it from their app", adviser("sync")["view"]["cases"], [])
print("all passed" if ok else "FAILED")
sys.exit(0 if ok else 1)
