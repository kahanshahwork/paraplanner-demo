"""
Goals, instructions and notes grouped by matter, and file names said to the model.

    python tests/matters_test.py

No model, no Office, no network. Guards: grouping can never lose, repeat or
reword a passage; the later models get each matter with its passages whole; each
prepared file is named to the model and in the picture as the file it came from.
"""
from __future__ import annotations

import base64
import json
import sys
import tempfile
from pathlib import Path

import _paths  # noqa: F401,E402

from app.services import ccm_tables, extraction, matters  # noqa: E402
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


print("-- every passage under exactly one matter ----------------------")
passages = [N("n1", "one"), N("n2", "two"), N("n3", "three"), N("n4", "four")]
ccm = {"narratives": passages, "matters": [
    {"matter_id": "m1", "title": "A", "narrative_ids": ["n1", "n3", "n9", "n1"], "differs": "one says 1, three says 3"},
    {"matter_id": "m1", "title": "B", "narrative_ids": ["n3", "n2"], "differs": ""},
    {"matter_id": "m3", "title": "empty", "narrative_ids": ["n9"]},
    "rubbish",
]}
got = matters.normalise(ccm)
check("ids placed once, unknown ones dropped, the left-over stands alone",
      [m["narrative_ids"] for m in got["matters"]], [["n1", "n3"], ["n2"], ["n4"]])
check("matter ids are unique", len({m["matter_id"] for m in got["matters"]}), 3)
check("the passages are not touched", got["narratives"], passages)
check("doing it again changes nothing", matters.normalise(got), got)
check("a picture without matters is left as it is", matters.normalise({"narratives": passages}), {"narratives": passages})

print("\n-- what the later models get ----------------------------------")
sent = matters.for_prompt(got)
check("the flat list gives way to the matters", ("narratives" in sent, "matters" in sent), (False, True))
check("every passage is there whole", [s for m in sent["matters"] for s in m["statements"]],
      [passages[0], passages[2], passages[1], passages[3]])
check("the disagreement stays visible", sent["matters"][0]["differs"], "one says 1, three says 3")
body, _ = ccm_tables.dump_with_tables(got, 1)
check("the same through the shared prompt text", json.loads(body)["matters"], sent["matters"])
check("the stored picture still has its flat list", "narratives" in got)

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
done = extraction._finish_picture({"narratives": passages}, r, got)
check("adding documents never loses the grouping",
      [m["narrative_ids"] for m in done["matters"]], [["n1", "n3"], ["n2"], ["n4"]])

print("\n-- later stages are told a chart exists -----------------------")
_, block = ccm_tables.for_prompt({"tables": [{"table_id": "t1", "name": "Flows.xlsx", "md": "| a |",
                                              "grid": {"media": ["Budget"]}}]})
check("the table says its charts are not attached", "charts or pictures (Budget) which are NOT attached" in block)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
