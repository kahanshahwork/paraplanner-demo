#!/usr/bin/env python3
"""The adviser's own message for a run — Extraction and Initial review.

    python tests/run_instruction_test.py

A stand-in model replaces the provider (no key, no network). What is real: the
routes, the message the model would be sent, the saved record and the run history.

WHAT THIS PINS (0.7.20).
  * The note is cleaned (trimmed, control characters out, blank runs collapsed),
    nothing is None, and a note over the limit is REFUSED — never quietly cut.
  * EXTRACTION, fresh and add: the note reaches the model after the instruction and
    before the documents, framed as a note and not a source; a run with no note
    sends no such block at all (so existing behaviour is byte-for-byte unchanged).
  * INITIAL REVIEW: the note follows the picture in the one user message; no note,
    no block.
  * It is stored on the record of the run that sent it, for BOTH kinds, and for a
    failed extraction too.
  * THE HISTORY: every run lists its own note; a later run with a different note
    does not change an earlier one; archived runs keep theirs; a run from before
    this existed shows none; the viewer's record carries it.
  * An over-long note is a 400 before the stream opens, on both routes.

MUTATION CHECK (each makes the named checks fail):
  services/extraction._user_content: drop the `note` appends        (reaches-the-model checks)
  routers/extraction: drop `"instruction": note` from either record  (stored / failed-run checks)
  services/run_history._summary: drop the "instruction" key          (history checks)
  services/readiness: drop `review["instruction"] = instruction`     (review stored check)
  run_instruction.clean: cut instead of raising                      (limit checks)
"""
import io
import json
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="ppinstr-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                       # noqa: E402
import test_activation_support                           # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient                # noqa: E402
from app.main import app                                  # noqa: E402
from app.services import model_router, extraction as xs, readiness as rd   # noqa: E402
from app.services import run_instruction as ri            # noqa: E402

PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}"
              + (f"\n         {note}" if note else ""))


def P(pid, label, value=None, status="established", **kw):
    return {"param_id": pid, "label": label, "value": value, "status": status,
            "provenance": [{"doc_id": "d1", "page": 1, "excerpt": "x"}], **kw}


PIC = {"subjects": [{"subject_id": "s1", "display_name": "Alex"}],
       "documents": [{"doc_id": "d1", "filename": "factfind.xlsx"}],
       "areas": [{"area_id": "a1", "label": "Income", "parameters": [P("p1", "Salary", 90000)]}],
       "narratives": [], "observations": []}

sent = []
reply = {"text": json.dumps(PIC)}


def fake_stream(**kw):
    sent.append(kw["messages"])
    yield {"type": "delta", "text": reply["text"]}
    yield {"type": "done", "text": reply["text"], "tokens_in": 100, "tokens_out": 50}


xs.comprehension_system_prompt = lambda: "test system prompt"
rd.readiness_system_prompt = lambda: "test review prompt"
rd.res_info = lambda: {"chars": 18}
rd._est_tokens_of_res.cache_clear()
model_router.router.stream = fake_stream


def flatten(content):
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))


def events_of(r):
    return [json.loads(f[5:]) for f in r.text.split("\n\n") if f.startswith("data:")]


print("\n-- cleaning ------------------------------------------------------")
check("nothing becomes None", ri.clean(None), None)
check("blank becomes None", ri.clean("  \n \t "), None)
check("trimmed", ri.clean("  hello  "), "hello")
check("control characters out, newlines kept", ri.clean("a\x00b\x07c\nd"), "abc\nd")
check("windows line ends become newlines", ri.clean("a\r\nb\rc"), "a\nb\nc")
check("blank runs collapse to one blank line", ri.clean("a\n\n\n\n\nb"), "a\n\nb")
check("exactly the limit is accepted", len(ri.clean("x" * ri.MAX_CHARS)), ri.MAX_CHARS)
try:
    ri.clean("x" * (ri.MAX_CHARS + 1))
    over = "accepted"
except ri.TooLong as exc:
    over = "refused" if str(ri.MAX_CHARS).replace(",", "") in str(exc).replace(",", "") else "refused-no-number"
check("one over the limit is refused, saying the limit", over, "refused")
check("no block when there is no note (extraction)", ri.for_extraction(None), None)
check("no block when there is no note (review)", ri.for_review(None), None)
blk = ri.for_extraction("line one\n\nline two")
check("the note is quoted line by line", "> line one\n>\n> line two" in blk, True)
check("and framed as not a source", "not a source" in blk, True)

with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Instr Firm"})
    adv = c.post("/api/advisors", json={"name": "Ann"}).json()["advisor_id"]
    cid = c.post("/api/clients", json={"display_name": "Alex", "advisor_id": adv}).json()["client_id"]
    case = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": "FY"}).json()["case_id"]
    base = f"/api/clients/{cid}/cases/{case}"

    def upload(name, text):
        from openpyxl import Workbook
        wb = Workbook(); wb.active["A1"] = text
        buf = io.BytesIO(); wb.save(buf)
        return c.post(f"{base}/upload", files={"files": (name, buf.getvalue(),
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})

    def select_only(names):
        prep = c.post(f"{base}/prepare").json()
        ids = [it["id"] for it in prep.get("items", []) if any(n in json.dumps(it) for n in names)]
        c.put(f"{base}/selection", json={"selected": ids})
        return ids

    def run(qs=""):
        r = c.get(f"{base}/extract-stream{qs}")
        return r, events_of(r)

    print("\n-- extraction, fresh, WITHOUT a note -----------------------------")
    upload("factfind.xlsx", "Fact find. Salary $90,000.")
    check("the file is selected", len(select_only(["factfind.xlsx"])), 1)
    r, ev = run()
    check("it completes", next(e for e in ev if e["type"] == "complete")["ok"], True, r.text[:300])
    check("no note block is sent", "ADVISER'S MESSAGE" in flatten(sent[-1][1]["content"]), False)
    check("the record carries no note", c.get(f"{base}/extraction").json().get("instruction"), None)

    print("\n-- extraction, fresh, WITH a note --------------------------------")
    NOTE1 = "The fact find is for the couple jointly.\nTake care over the super balances."
    r, ev = run("?run_id=run-a&instruction=" + NOTE1.replace("\n", "%0A").replace(" ", "%20"))
    check("it completes", next(e for e in ev if e["type"] == "complete")["ok"], True, r.text[:300])
    text = flatten(sent[-1][1]["content"])
    check("the note reaches the model", "The fact find is for the couple jointly." in text, True)
    check("both lines of it", "Take care over the super balances." in text, True)
    parts = [p_.get("text", "") for p_ in sent[-1][1]["content"]]
    i_instr = next(i for i, t in enumerate(parts) if "COMPLETENESS IS MANDATORY" in t)
    i_note = next(i for i, t in enumerate(parts) if "ADVISER'S MESSAGE" in t)
    i_doc = next(i for i, t in enumerate(parts) if "Fact find. Salary" in t)
    check("it follows the instruction and precedes the documents", i_instr < i_note < i_doc, True, str((i_instr, i_note, i_doc)))
    check("it is framed as a note, not a source", "not a source" in parts[i_note], True)
    rec = c.get(f"{base}/extraction").json()
    check("the record keeps it, exactly", rec["instruction"], NOTE1)

    print("\n-- extraction, add, with a DIFFERENT note ------------------------")
    upload("payslip.xlsx", "Payslip. Bonus 5,000.")
    select_only(["payslip.xlsx"])
    NOTE2 = "Payslip is Alex's only."
    r, ev = run("?mode=add&instruction=" + NOTE2.replace(" ", "%20"))
    check("the add run completes", next(e for e in ev if e["type"] == "complete")["ok"], True, r.text[:300])
    parts = [p_.get("text", "") for p_ in sent[-1][1]["content"]]
    i_ext = next(i for i, t in enumerate(parts) if "extending" in t.lower())
    i_note = next(i for i, t in enumerate(parts) if "ADVISER'S MESSAGE" in t)
    i_pic = next(i for i, t in enumerate(parts) if "EXISTING PICTURE" in t and i != i_ext)
    check("on an add run the note follows the extension instruction and precedes the picture",
          i_ext < i_note < i_pic, True, str((i_ext, i_note, i_pic)))
    check("the second note is the one sent", "Payslip is Alex's only." in flatten(sent[-1][1]["content"]), True)
    check("not the first", "couple jointly" in flatten(sent[-1][1]["content"]), False)

    print("\n-- the history shows each run with its own note ------------------")
    runs = c.get(f"{base}/extraction/runs").json()["runs"]
    check("three runs, newest first", [r_["mode"] for r_ in runs], ["add", "fresh", "fresh"])
    check("each lists its own note", [r_["instruction"] for r_ in runs], [NOTE2, NOTE1, None])
    first = runs[1]
    got = c.get(f"{base}/extraction/runs/{first['run_id']}").json()
    check("an earlier run, opened, still carries its note", got["instruction"], NOTE1)

    print("\n-- a failed extraction keeps its note ----------------------------")
    reply["text"] = "I am sorry, I cannot do that."
    r, ev = run("?mode=add&instruction=Try%20again%20please")
    check("the run reports failure", next(e for e in ev if e["type"] == "complete")["ok"], False)
    runs = c.get(f"{base}/extraction/runs").json()["runs"]
    failed = [x for x in runs if not x["ok"]]
    check("the failed attempt is listed with its note", [x["instruction"] for x in failed], ["Try again please"])
    reply["text"] = json.dumps(PIC)

    print("\n-- a note that is too long is refused before the stream opens ----")
    r = c.get(f"{base}/extract-stream?instruction=" + "x" * (ri.MAX_CHARS + 1))
    check("extraction answers 400", r.status_code, 400)
    check("and says why", "limit" in r.text, True)
    r = c.get(f"{base}/review/stream?instruction=" + "x" * (ri.MAX_CHARS + 1))
    check("review answers 400", r.status_code, 400)

    print("\n-- initial review -------------------------------------------------")
    def review(qs=""):
        r = c.get(f"{base}/review/stream{qs}")
        return r, events_of(r)

    # THE LATEST EXTRACTION FAILED (the attempt above), so extraction.json holds a
    # failed record. The review must still find the newest GOOD picture in the run
    # history rather than say there is none.
    REVIEW = {"findings": [], "confirmations": [], "candidates": []}
    reply["text"] = json.dumps(REVIEW)
    good_id = next(x["run_id"] for x in c.get(f"{base}/extraction/runs").json()["runs"] if x["ok"])
    check("the latest extraction record is a failed one", c.get(f"{base}/extraction").json()["ok"], False)
    r, ev = review()
    done = next((e for e in ev if e.get("type") == "complete"), None)
    check("a review after a failed re-extraction still runs", done is not None, True, r.text[:300])
    check("on the newest good picture", done["review"]["draft_run_id"] if done else None, good_id)
    check("and says it is a draft", done["review"]["ccm_source"] if done else None, "draft")

    # a case that never had a good extraction still has nothing to review
    case2 = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2027", "name": "FY2"}).json()["case_id"]
    r2 = c.get(f"/api/clients/{cid}/cases/{case2}/review/stream")
    check("a case with no good extraction is still told so",
          any(e.get("reason") == "no_draft" for e in events_of(r2)), True)

    # a good extraction again, so the rest runs on a normal case
    r, ev = run("?mode=add")
    check("a good extraction again", next(e for e in ev if e["type"] == "complete")["ok"], True)

    r, ev = review()
    done = next((e for e in ev if e.get("type") == "complete"), None)
    check("a review without a note completes", done is not None, True, r.text[:400])
    check("no note block is sent", "ADVISER'S MESSAGE" in sent[-1][1]["content"], False)
    check("the message is the picture alone", sent[-1][1]["content"].lstrip().startswith("===== DRAFT CLIENT CASE MEMORY"), True,
          str(sent[-1][1]["content"])[:80])
    check("it stores no note", c.get(f"{base}/review").json()["review"].get("instruction"), None)

    RN1 = "Look hard at the insurance cover."
    r, ev = review("?instruction=" + RN1.replace(" ", "%20"))
    done = next((e for e in ev if e.get("type") == "complete"), None)
    check("a review with a note completes", done is not None, True, r.text[:400])
    content = sent[-1][1]["content"]
    check("the note reaches the model", RN1 in content, True)
    check("after the picture, not before", content.index("DRAFT CLIENT CASE MEMORY") < content.index("ADVISER'S MESSAGE"), True)
    check("framed as not narrowing the review", "does not narrow the review" in content, True)
    check("the review record keeps it", c.get(f"{base}/review").json()["review"]["instruction"], RN1)

    print("\n-- the review history ----------------------------------------------")
    r, ev = review("?instruction=Second%20look%20at%20the%20debts")
    rruns = c.get(f"{base}/review/runs").json()["runs"]
    check("four reviews", len(rruns), 4)
    check("each lists its own note", [x["instruction"] for x in rruns],
          ["Second look at the debts", RN1, None, None])
    old = rruns[1]
    rec = c.get(f"{base}/review/runs/{old['run_id']}").json()["review"]
    check("an earlier review opened keeps its note", rec["instruction"], RN1)

print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
