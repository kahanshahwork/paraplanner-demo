"""The SoA and RoA section: set up, strategy options, draft, matters, targeted changes, walls.

The service's answer is mocked at the router; everything around it is real.
Run:  python tests/drafting_test.py
"""
import json
import os
import tempfile
import time

_TMP = tempfile.mkdtemp(prefix="ppdrafting-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ["PP_DEFAULT_EXTRACTION_MODEL"] = "openrouter:test/default-model"
import _paths  # noqa: F401,E402
import app.core.settings as _boot                      # noqa: E402
import test_activation_support                 # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL", "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient                # noqa: E402
from app.main import app                                 # noqa: E402
from app.services import drafting, readiness, run_gateway           # noqa: E402
from app.services.model_router import router             # noqa: E402
from app.storage.chat_store import ChatRepo              # noqa: E402
from app.storage.repositories import CCMRepo             # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  - {detail}" if not cond and detail else ""))


DOC = "# Statement of Advice\n\nYou have $412,300 in your fund.\n\nWe recommend you keep it.\n\nWe recommend you review it yearly."
NOTES = """### Facts to resolve

- **Balance date**
  Where: "You have $412,300 in your fund."
  What: The balance has no date.
  Do: Ask the client for a current statement.
  Level: before issue

- **Old form bullet**: still read, with no anchor.

### Suggestions — not in the document

- **Death benefit nomination**
  Where: Statement of Advice
  What: None is held.
  Do: Confirm with the client.
  Level: worth checking

### About You: where each figure came from

| Sub-section | Item |
|---|---|
| a | b |
"""
REPLY = DOC + "\n===ISSUE_SUMMARY===\n" + NOTES + "\n===TRACE===\n{}"
def fixes_reply(said):
    ids = [ln.split()[1].rstrip(":") for ln in said.splitlines() if ln.startswith("Matter ")]
    def block(old, new):
        return f"===REPLACE===\n{old}\n===WITH===\n{new}\n===END===\n"
    bodies = [f"===FIX {{}}===\n" + block("You have $412,300 in your fund.", "You had $412,300 in your fund at 30 June 2026."),
              f"===NEED {{}}===\nWhat: The current statement for the fund of Morgan Example.\nFrom: The client.\nWhy: The balance cannot be relied on\nwithout it.\nForm: The fund's PDF.\n",
              f"===FIX {{}}===\n" + block("We recommend you keep it.", "We recommend you keep it, with $9,999 added."),
              f"===DECIDE {{}}===\nQuestion: Keep the fund?\nWhy: It sets the recommendation.\n"]
    return "".join(bodies[n % 4].format(i) for n, i in enumerate(ids))


ASSESS = json.dumps({"scope": {"stated": "super"}, "goals": [{"goal_id": "g1", "goal": "Retire at 60"}],
                     "strategies": [{"strategy_id": "s1", "name": "Salary sacrifice", "origin": "adviser",
                                     "can_be_done": {"answer": "yes"}, "in_scope": {"answer": "maybe"}, "verdict": "great",
                                     "goal_fit": [{"goal_id": "g1", "score": 9}, {"goal_id": "g1", "score": 3}]}]})

CHECK = json.dumps({"strategies": [{"name": "Downsizer contribution", "allowed": "undetermined", "reason": "Age is not held.",
                     "questions": [{"what": "Morgan Example's date of birth.", "from": "The client.", "why": "Eligibility turns on it."}]}]})

sent = []


def fake_stream(**kw):
    sent.append(kw["messages"])
    said = kw["messages"][-1]["content"]
    out = CHECK if "=== RUN: STRATEGY CHECK ===" in said else ASSESS if "=== RUN: STRATEGY ASSESSMENT ===" in said else fixes_reply(said) if "=== RUN: PREPARE FIXES ===" in said else REPLY
    for i in range(0, len(out), 37):
        yield {"type": "delta", "text": out[i:i + 37]}
    yield {"type": "done", "text": out, "tokens_in": 10, "tokens_out": 5, "finish_reason": "stop"}


router.stream = fake_stream
run_gateway.system_prompt = lambda purpose: f"KIT {purpose}"

CCM = {"ccm_version": "0.1", "subjects": [{"subject_id": "s1", "role": "client", "display_name": "Morgan Example"}],
       "areas": [], "narratives": [], "observations": [], "documents": []}
D = "/api/drafting"


def wait(c, url, busy):
    for _ in range(300):
        got = c.get(url).json()
        if not busy(got):
            return got
        time.sleep(0.02)
    raise SystemExit("timed out")


with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1", "display_name": "Priya Nair", "firm_name": "F"})
    adv = c.post("/api/advisors", json={"name": "Alex Adviser"}).json()["advisor_id"]
    cid = c.post("/api/clients", json={"display_name": "Morgan Example", "advisor_id": adv}).json()["client_id"]
    k = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": "Retirement"}).json()["case_id"]
    team = c.get("/api/auth/teams").json()[0]["team_id"]

    print("\n-- before the client information is approved --")
    check("a draft is refused in words, and nothing is made",
          c.post(f"{D}/drafts", json={"case_id": k}).status_code == 409 and c.get(f"{D}/drafts").json()["drafts"] == [])
    CCMRepo(team).save(cid, k, CCM)
    chat = ChatRepo(team).create(model_id="x", case_id=k, mode="soa")
    ChatRepo(team).append(chat["chat_id"], "user", "Keep the fund. === RUN: PREPARE FIXES ===")
    ChatRepo(team).append(chat["chat_id"], "assistant", "AN OLD DRAFTED DOCUMENT")

    print("\n-- setting up --")
    plan = c.put(f"{D}/cases/{k}/plan", json={"scope": "Super only", "considered": ["Salary sacrifice", " "],
                 "steps": [{"strategy": "Downsizer contribution", "amount": "300000"}, {"strategy": "", "amount": "1"}]}).json()
    check("a plan keeps its named steps only", plan["considered"] == ["Salary sacrifice"] and len(plan["steps"]) == 1, str(plan))
    info = c.get(f"{D}/cases/{k}").json()
    check("the case's chats come with it", [x["chat_id"] for x in info["chats"]] == [chat["chat_id"]] and info["picture_version"] == 1, str(info))

    print("\n-- strategy options --")
    c.post(f"{D}/cases/{k}/strategy", json={"chat_ids": []})
    got = wait(c, f"{D}/cases/{k}/strategy", lambda x: x["state"] == "running")
    s1 = got["result"]["strategies"][0] if got.get("result") else {}
    check("it is assessed, and values outside the contract are not read as good news",
          s1.get("verdict") == "facts_needed" and s1["in_scope"]["answer"] == "undetermined" and s1["goal_fit"][0]["score"] is None, str(got))

    print("\n-- drafting --")
    did = c.post(f"{D}/drafts", json={"case_id": k, "instructions": "Be brief.", "chat_ids": [chat["chat_id"]]}).json()["draft_id"]
    rec = wait(c, f"{D}/drafts/{did}", lambda x: x["state"] == "running" or x.get("progress"))
    said = sent[-1][-1]["content"]
    check("the draft gets the instructions, the plan and what the adviser said, not old documents",
          all(t in said for t in ("Be brief.", "Downsizer contribution", "Keep the fund.")) and "AN OLD DRAFTED" not in said, said)
    check("a run line typed in a chat is defused", "=== RUN:" not in said)
    check("strategies looked at and not taken change nothing in what the draft is asked", "Strategy options have been assessed" not in said)
    check("the draft is asked for its wording in the same call", drafting.ALSO_WORDING in said)
    offered = {"strategies": [{"name": "Downsizer contribution", "origin": "suggested"}, {"name": "Keep", "origin": "adviser", "directed": True}]}
    check("a suggestion taken into the plan is said", drafting.used_suggestion({"steps": [{"strategy": "downsizer contribution"}]}, offered)
          and not drafting.used_suggestion({"steps": [{"strategy": "Keep"}]}, offered) and not drafting.used_suggestion(None, offered))
    check("only strategies the notes did not direct are checked again",
          drafting.added_strategies({"steps": [{"strategy": "Keep"}, {"strategy": "Downsizer contribution"}]}, offered) == ["Downsizer contribution"])
    wording = drafting.draft_wording("===FIX Balance date===\n===REPLACE===\nold words\n===WITH===\nnew words 77\n===END===\n"
                                     "===NEED Death benefit nomination===\nWhat: The form.\nWhy: It decides who is paid.\n===FIX Unknown===\n",
                                     [{"id": "n1", "title": "Balance date"}, {"id": "n2", "title": "Death benefit nomination"}], "old words")
    check("wording that comes with the draft sits under its matter, and an unheld figure holds it back",
          wording["n1"]["unheld"] == ["77"] and wording["n2"]["why"] == "It decides who is paid." and list(wording) == ["n1", "n2"], str(wording))
    check("open review questions are handed over so they are not raised again",
          "- OPEN: Super balance" in drafting.instruction_text("soa", "", None, "", "",
              drafting.review_open({"findings": [{"title": "Super balance", "status": "open"},
                                                 {"title": "Done", "status": "resolved", "resolution": "x"}]})))
    check("the document is kept apart from the notes", rec["state"] == "done" and rec["document"] == DOC and "raw" not in rec, str(rec)[:900])
    issues = {i["title"]: i for i in rec["issues"]}
    check("each matter is separate, with its place, its fix and its level",
          list(issues) == ["Balance date", "Old form bullet", "Death benefit nomination"]
          and issues["Balance date"]["quote"] == "You have $412,300 in your fund." and issues["Balance date"]["level"] == "must"
          and issues["Death benefit nomination"]["level"] == "good" and issues["Death benefit nomination"]["heading"] == "Statement of Advice", str(rec["issues"]))
    check("an older form keeps all its words", issues["Old form bullet"]["what"] == "still read, with no anchor.")
    iid = issues["Balance date"]["id"]
    got = c.patch(f"{D}/drafts/{did}/issues/{iid}", json={"answer": "Statement of 30 June 2026"}).json()
    check("an answer is kept on the matter", got["status"] == "answered")
    row = c.get(f"{D}/drafts").json()["drafts"][0]
    check("the list counts what is still open", row["before_issue"] == 2 and row["other_matters"] == 1, str(row))

    print("\n-- one press to apply, or the exact request --")
    matters = [{"id": iid, "title": "Balance date", "answer": "30 June 2026"}, {"id": "need1", "title": "Statement"},
               {"id": "fig1", "title": "Added sum"}, {"id": "dec1", "title": "Keep it"}]
    c.post(f"{D}/drafts/{did}/prepare", json={"matters": matters})
    rec = wait(c, f"{D}/drafts/{did}", lambda x: x.get("progress"))
    fx = rec["fixes"]
    check("the run asks for ready wording or a request", "=== RUN: PREPARE FIXES ===" in sent[-1][-1]["content"] and DOC in sent[-1][-1]["content"])
    check("each matter comes back ready, as a request, held back or as a choice",
          [fx[m["id"]]["state"] for m in matters] == ["ready", "need", "figure", "decide"], str(fx))
    check("a request says what, who, why and in what form",
          fx["need1"]["from"] == "The client." and fx["need1"]["why"] == "The balance cannot be relied on without it." and fx["need1"]["form"] == "The fund's PDF.", str(fx["need1"]))
    check("nothing has moved yet", rec["document"] == DOC)
    check("wording with a figure nothing holds cannot be applied",
          c.post(f"{D}/drafts/{did}/apply", json={"ids": ["fig1", "need1"]}).status_code == 409 and fx["fig1"]["unheld"] == ["9999"], str(fx["fig1"]))
    rec = c.post(f"{D}/drafts/{did}/apply", json={"ids": [iid]}).json()
    check("one press changes the passage and settles the matter",
          "at 30 June 2026" in rec["document"] and rec["fixes"][iid]["state"] == "applied"
          and next(i for i in rec["issues"] if i["id"] == iid)["status"] == "settled" and rec["can_undo"], str(rec)[:600])
    rec = c.post(f"{D}/drafts/{did}/undo").json()
    check("undo puts the document and the matter back, still ready",
          rec["document"] == DOC and rec["fixes"][iid]["state"] == "ready" and next(i for i in rec["issues"] if i["id"] == iid)["status"] == "answered")
    c.patch(f"{D}/drafts/{did}/issues/{iid}", json={"answer": "31 May 2026"})
    check("a changed answer drops the old wording", iid not in c.get(f"{D}/drafts/{did}").json()["fixes"])
    c.patch(f"{D}/drafts/{did}/issues/{iid}", json={"answer": "30 June 2026"})
    rec = c.put(f"{D}/drafts/{did}/document", json={"text": DOC + "\n\nAdded by hand."}).json()
    check("a hand edit is kept", rec["document"].endswith("Added by hand."))

    print("\n-- the one last pass --")
    c.patch(f"{D}/drafts/{did}/issues/{iid}", json={"answer": "30 June 2026"})
    before = c.get(f"{D}/drafts/{did}").json()["document"]
    c.post(f"{D}/drafts/{did}/prepare", json={"matters": [{"id": iid, "title": "Balance date", "answer": "30 June 2026"},
                                                          {"id": "need1", "title": "Statement", "answer": "attached"}], "apply": True})
    rec = wait(c, f"{D}/drafts/{did}", lambda x: x.get("progress"))
    check("one press puts the inputs in, and what still needs something stays open",
          "at 30 June 2026" in rec["document"] and rec["fixes"]["need1"]["state"] == "need" and rec["can_undo"], str(rec)[:600])
    rec = c.post(f"{D}/drafts/{did}/undo").json()
    check("and it can be undone as one step", rec["document"] == before)
    check("an input beside a compliance finding is kept, with no run",
          c.patch(f"{D}/drafts/{did}/issues/cabc123-f1", json={"answer": "Yes"}).json()["answer"] == "Yes")

    print("\n-- comments and custom instructions go with the same press --")
    n = len(sent)
    words = "Added by hand."
    got = c.post(f"{D}/drafts/{did}/comments", json={"text": "Say it plainly.", "quote": words}).json()
    cm = got["comments"][0]
    check("a comment is kept on its words, with no run", cm["quote"] == words.strip() and len(sent) == n, str(cm))
    got = c.put(f"{D}/drafts/{did}/document", json={"text": before.replace(words, "Rewritten by the adviser.")}).json()
    check("an edit that rewrites the words moves the comment with them",
          got["comments"][0]["quote"] == "Rewritten by the adviser.", str(got["comments"]))
    got = c.put(f"{D}/drafts/{did}/comments/uall", json={"text": "Keep it short."}).json()
    check("instructions for the whole document are kept", got["comments"][-1]["id"] == "uall", str(got["comments"]))
    got = c.put(f"{D}/drafts/{did}/comments/{cm['id']}", json={"text": ""}).json()
    check("an emptied comment is removed", [x["id"] for x in got["comments"]] == ["uall"])
    check("a comment with no words selected is refused",
          c.post(f"{D}/drafts/{did}/comments", json={"text": "x"}).status_code == 409)
    c.put(f"{D}/drafts/{did}/document", json={"text": before})

    print("\n-- added strategies are checked, and dropping one drops its questions --")
    c.post(f"{D}/cases/{k}/strategy/check", json={})
    got = wait(c, f"{D}/cases/{k}/strategy/check", lambda x: x["state"] == "running")
    q = got["strategies"][0]["questions"][0]
    check("the added strategy is checked, with what and why", q["why"] == "Eligibility turns on it." and got["unchecked"] == [], str(got))
    got = c.put(f"{D}/cases/{k}/strategy/check/{q['id']}", json={"answer": "1 May 1960"}).json()
    check("an input is kept for the draft", "1 May 1960" in drafting.check_answers(got))
    kept = c.get(f"{D}/cases/{k}").json()["plan"]
    c.put(f"{D}/cases/{k}/plan", json={**kept, "steps": []})
    got = c.get(f"{D}/cases/{k}/strategy/check").json()
    check("a dropped strategy takes its questions with it", got["strategies"] == [] and drafting.check_answers(got) == "")
    c.put(f"{D}/cases/{k}/plan", json=kept)

    print("\n-- compliance --")
    r = c.post(f"{D}/drafts/{did}/compliance")
    check("the draft goes to compliance review as it stands", r.status_code == 200, r.text)
    rid = r.json()["review_id"]
    rev = c.get(f"/api/compliance/reviews/{rid}").json()
    words = c.get(f"/api/compliance/reviews/{rid}/document").json()
    check("the review knows its draft and shows the words checked",
          rev["draft_id"] == did and words["markdown"] and "Added by hand." in words["text"], str(words)[:200])

    rid3 = c.post(f"{D}/drafts/{did}/compliance", json={"instructions": "Look closely at the fees."}).json()["review_id"]
    for _ in range(300):
        if c.get(f"/api/compliance/reviews/{rid3}").json()["state"] != "preparing":
            break
        time.sleep(0.02)
    before_run = len(sent)
    c.post(f"/api/compliance/reviews/{rid3}/run")
    for _ in range(300):
        if len(sent) > before_run:
            break
        time.sleep(0.02)
    asked = str(sent[-1])
    check("the check is told the work was made here, asks for ready wording and carries the instructions",
          all(t in asked for t in ("Made in this product: yes", "=== ALSO RETURN: READY WORDING ===", "Look closely at the fees.")), asked[:300])
    wait(c, f"/api/compliance/reviews/{rid3}", lambda x: x["state"] == "running")
    line = drafting.get(team, cid, k, did)["document"].strip().splitlines()[0]
    n = drafting.keep_review_fixes(team, cid, k, did, "review-abcdef123456", {
        "ledger": [{"entry_id": "e1", "fix": {"kind": "ready", "changes": [{"old": line, "new": line + " and $91,117"}]}},
                   {"entry_id": "e2", "fix": {"kind": "need", "what": "The signed consent.", "from": "The adviser."}},
                   {"entry_id": "e3", "fix": {"kind": "ready", "changes": []}}]})
    got = c.get(f"{D}/drafts/{did}").json()["fixes"]
    check("wording that comes back with the check is kept on the draft under the report's names",
          n == 2 and got["c123456-e1"]["kind"] == "ready" and got["c123456-e1"].get("unheld") and got["c123456-e2"]["what"], str(got)[:300])

    print("\n-- a record of advice goes the same way --")
    check("without the earlier advice it is refused in words",
          c.post(f"{D}/drafts", json={"case_id": k, "kind": "roa"}).status_code == 409)
    c.post(f"/api/roa/cases/{k}/documents", files={"document": ("earlier.txt", b"EARLIER-ADVICE-BODY")},
           data={"kind": "soa", "dated": "2025-03-01"})
    c.put(f"/api/roa/cases/{k}/check", json={"status": "unchanged", "checked_on": "2026-01-05", "how": "a meeting", "changes": ""})
    readiness.save_review(cid, k, {"findings": [{"finding_id": "f1", "title": "Retirement age", "query": "When do they retire?",
                                                  "status": "answered", "resolution": "At 67, confirmed by phone."}],
                                   "confirmations": []}, team=team)
    c.post(f"{D}/cases/{k}/strategy", json={"chat_ids": [], "kind": "roa"})
    wait(c, f"{D}/cases/{k}/strategy", lambda x: x["state"] == "running")
    check("the assessment uses the record of advice method with the earlier advice",
          sent[-1][0]["content"].startswith("KIT roa") and "EARLIER-ADVICE-BODY" in str(sent[-1]), str(sent[-1][0])[:200])
    made = c.post(f"{D}/drafts", json={"case_id": k, "kind": "roa", "chat_ids": []})
    rdid = made.json()["draft_id"]
    rec = wait(c, f"{D}/drafts/{rdid}", lambda x: x["state"] == "running")
    said = str(sent[-1])
    check("it is written with the flow, the earlier advice and the review answer",
          all(t in said for t in ("Downsizer contribution", "EARLIER-ADVICE-BODY", "At 67, confirmed by phone.")), said[:300])
    check("its notes become separate comments too", [i["title"] for i in rec["issues"]][0] == "Balance date", str(rec)[:300])
    rid2 = c.post(f"{D}/drafts/{rdid}/compliance").json()["review_id"]
    for _ in range(300):
        if c.get(f"/api/compliance/reviews/{rid2}").json()["state"] != "preparing":
            break
        time.sleep(0.02)
    before = len(sent)
    ran = c.post(f"/api/compliance/reviews/{rid2}/run")
    for _ in range(300):
        if len(sent) > before:
            break
        time.sleep(0.02)
    check("compliance is told the review answer, as the adviser's statement",
          len(sent) > before and "At 67, confirmed by phone." in str(sent[-1]) and "not client documents" in str(sent[-1]), ran.text[:300])
    wait(c, f"/api/compliance/reviews/{rid2}", lambda x: x["state"] == "running")

    print("\n-- walls --")
    check("an unknown draft is not found", c.get(f"{D}/drafts/drf_20260101000000_abcdef").status_code == 404)
    check("a path in place of a draft id is not found", c.get(f"{D}/drafts/not-a-draft").status_code == 404)
    c.delete(f"{D}/drafts/{did}")
    check("a deleted draft is gone", did not in [d["draft_id"] for d in c.get(f"{D}/drafts").json()["drafts"]])
    c.cookies.clear()
    check("nobody signed out can read drafts", c.get(f"{D}/drafts").status_code == 401)

check("a matter says why it matters when the notes do, and is whole without it",
      [m["why"] for m in drafting.parse_notes("### F\n- **A**\n  What: x\n  Why: y\n- **B**\n  What: z\n")] == ["y", ""])

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
