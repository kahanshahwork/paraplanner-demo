"""
What the app fills in the client picture, and file names said to the model.

    python tests/picture_test.py

No model, no Office, no network. Guards: every source is kept; the rest of the
app finds the fields it reads; pictures saved earlier still read; each prepared
file is named to the model and in the picture as the file it came from.
"""
from __future__ import annotations

import base64
import json
import sys
import tempfile
from pathlib import Path

import _paths  # noqa: F401,E402

from app.services import ccm_tables, extraction, picture  # noqa: E402
from app.services.render_layer import RenderedFile, RenderResult  # noqa: E402

PASS = FAIL = 0


def check(name, got, want=True):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}")


def N(i, words):
    return {"narrative_id": i, "kind": "note", "subject_scope": ["joint"], "verbatim": words,
            "source": {"doc_id": "d1", "excerpt": words}}


print("-- what the app fills -----------------------------------------")
answer = {"narratives": [{"narrative_id": "n1", "kind": "goal", "subject_scope": ["joint"],
                          "statement": "They want to retire at 60.",
                          "sources": [{"doc_id": "d1", "excerpt": "retire at 60", "page": 1},
                                      {"doc_id": "d2", "excerpt": "stop work at 60", "page": None}]}],
          "areas": [{"area_id": "a", "parameters": [
              {"param_id": "p1", "value": 1, "status": "established",
               "provenance": [{"doc_id": "d1"}, {"doc_id": "d2"}, {"doc_id": "d1"}]}]}],
          "observations": [{"observation_id": "o1", "text": "x"}]}
got = picture.settle(answer)
n, p = got["narratives"][0], got["areas"][0]["parameters"][0]
check("the fields the rest of the app reads", (n["verbatim"], n["source"]["doc_id"], n["status"], n["authored_by"]),
      ("They want to retire at 60.", "d1", "as_written", "model"))
check("every other document that states a value", (p["corroborated_by"], p["conflict"], p["authored_by"]), (["d2"], None, "model"))
check("observations start unacknowledged", got["observations"][0]["acknowledged"], False)
check("doing it again changes nothing", picture.settle(got), got)
check("the answer itself is not touched", "verbatim" in answer["narratives"][0], False)

old = {"narratives": [N("n1", "one"), N("n2", "two")], "matters": [{"matter_id": "m1", "narrative_ids": ["n1", "n2"]}]}
got_old = picture.settle(old)
check("a picture saved earlier reads the same way",
      (got_old["narratives"][0]["statement"], got_old["narratives"][0]["sources"], "matters" in got_old),
      ("one", [{"doc_id": "d1", "excerpt": "one"}], False))

print("\n-- what the models get ----------------------------------------")
sent = json.loads(ccm_tables.dump_with_tables(got, 1)[0])["narratives"][0]
check("later stages get the words once, under the name they know",
      ("verbatim" in sent, "statement" in sent, "source" in sent, len(sent["sources"])), (True, False, False, 2))
upd = picture.for_update(got)["narratives"][0]
check("an update gets them under the name it writes", ("statement" in upd, "verbatim" in upd), (True, False))

print("\n-- an update keeps every passage ------------------------------")
from app.services import extension  # noqa: E402
new = picture.settle({"narratives": [{"narrative_id": "n1", "statement": "They want to retire at 60.",
                                      "sources": [{"doc_id": "d3", "excerpt": "age 60"}]}]})
merged, _report = extension.reconcile(got, new)
check("old passages stay beside the new one",
      [s["doc_id"] for s in merged["narratives"][0]["sources"]], ["d1", "d2", "d3"])

mine = picture.settle({"narratives": [{"narrative_id": "n1", "statement": "My wording.", "authored_by": "advisor",
                                       "sources": [{"doc_id": "d1", "excerpt": "retire at 60"}]}]})
merged, _report = extension.reconcile(mine, new)
kept = merged["narratives"][0]
check("the adviser's wording stays and the new document is cited",
      (kept["statement"], [s["doc_id"] for s in kept["sources"]]), ("My wording.", ["d1", "d3"]))

print("\n-- an acknowledged item opens again when there is something new ----")
def one(value, status, **more):
    return picture.settle({"areas": [{"area_id": "a", "label": "A", "parameters": [
        {"param_id": "p1", "label": "Salary", "owner": "s1", "value": value, "status": status,
         "provenance": [], **more}]}]})
def ack(merged): return merged["areas"][0]["parameters"][0].get("acknowledged")
was = one(None, "not_held", acknowledged=True)
check("still blank stays acknowledged", ack(extension.reconcile(was, one(None, "not_held"))[0]), True)
check("a value found reopens it", ack(extension.reconcile(was, one(5, "established", acknowledged=True))[0]), False)
clash = one(None, "conflicted", acknowledged=True, conflict={"values": [{"value": 1, "doc_id": "d1"}, {"value": 2, "doc_id": "d2"}]})
check("a new disagreement reopens it", ack(extension.reconcile(was, clash)[0]), False)
held = one(1, "established", acknowledged=True)
check("a different value reopens it", ack(extension.reconcile(held, one(2, "established", acknowledged=True))[0]), False)
own = one(None, "not_held", acknowledged=True, authored_by="advisor")
kept = extension.reconcile(own, one(3, "established"))[0]
check("the adviser's own blank is kept and reopened", (ack(kept), kept["areas"][0]["parameters"][0]["value"]), (False, None))

print("\n-- an update is not sent what the app fills, and loses nothing ---")
had = one(5, "established", corroborated_by=["d9"], canonical_ref=None)
had["areas"][0]["parameters"][0]["provenance"] = [{"doc_id": "d1", "excerpt": "5", "page": None, "as_at": None}]
seen = picture.for_update(had)["areas"][0]["parameters"][0]
check("defaults are left out", (sorted(set(seen) & {"authored_by", "canonical_ref", "conflict", "unit"}), seen["provenance"]),
      ([], [{"doc_id": "d1", "excerpt": "5"}]))
check("the adviser's marks stay", picture.for_update(own)["areas"][0]["parameters"][0]["authored_by"], "advisor")
back = picture.settle({"areas": [{"area_id": "a", "parameters": [
    {"param_id": "p1", "label": "Salary", "owner": "s1", "value": 5, "status": "established",
     "provenance": [{"doc_id": "d2", "excerpt": "five"}]}]}]})
p = extension.reconcile(had, back)[0]["areas"][0]["parameters"][0]
check("every document that stated it is still there",
      ([s["doc_id"] for s in p["provenance"]], "d9" in p["corroborated_by"]), (["d1", "d2"], True))

print("\n-- files are named to the model and in the picture ------------")
tmp = Path(tempfile.mkdtemp())
(tmp / "Email.pdf").write_bytes(b"%PDF-1.4 x")
(tmp / "Flows.md").write_text("| a |", encoding="utf-8")
(tmp / "Flows.pdf").write_bytes(b"%PDF-1.4 chart")
r = RenderResult(files=[RenderedFile("Email.pdf", tmp / "Email.pdf", "pdf", sel_id="a"),
                        RenderedFile("Flows.md", tmp / "Flows.md", "sheet", sel_id="b", companion="Flows.pdf")],
                 manifest=[{"id": "a", "source": "Email.msg.docx"}, {"id": "b", "source": "Flows.xlsx"}])
parts = extraction._user_content(r, "openrouter", None)
texts = [p["text"] for p in parts if p["type"] == "text"]
check("each file is announced by the name it was uploaded under",
      [t.splitlines()[0] for t in texts if t.startswith("--- Document file name")],
      ["--- Document file name: Email.msg.docx ---", "--- Document file name: Flows.xlsx ---"])
pdfs = [base64.b64decode(p["file"]["file_data"].split(",")[1]) for p in parts if p["type"] == "file"]
check("a workbook with charts goes as text and as PDF", pdfs, [b"%PDF-1.4 x", b"%PDF-1.4 chart"])
done = extraction._finish_picture({"documents": [{"doc_id": "d1", "filename": "Email.pdf"},
                                                 {"doc_id": "d2", "filename": "Flows.md"}]}, r)
check("the picture names the uploaded files",
      [d["filename"] for d in done["documents"]], ["Email.msg.docx", "Flows.xlsx"])
print("\n-- later stages are told a chart exists -----------------------")
_, block = ccm_tables.for_prompt({"tables": [{"table_id": "t1", "name": "Flows.xlsx", "md": "| a |",
                                              "grid": {"media": ["Budget"]}}]})
check("the table says its charts are not attached", "charts or pictures (Budget) which are NOT attached" in block)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
