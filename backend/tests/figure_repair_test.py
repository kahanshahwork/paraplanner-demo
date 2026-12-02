"""
A diagram the model wrote badly is repaired in place; the server's half of that.

Run:  python tests/figure_repair_test.py

WHAT THIS PINS. The screen judges a repair (the real Mermaid parser, and "says exactly
what the model said" -- frontend/src/features/rich/figureRepair.test.mjs). The server
carries it: it finds the figure in a stored message and replaces ONLY that figure's
inside, in every field that holds it (including `raw`, which the model reads back as its
own history); it asks the chat's own model for a syntax-only repair of one figure; and it
remembers figures given up on so a reload does not ask again.

THE THINGS THAT MUST NOT HAPPEN, each checked below: a repair reaching outside a figure's
fence; a repair of a figure that is not in the chat (the endpoint is not a free model
call); a model error becoming an error on the screen; the model being sent anything but the
one figure and the parser's complaint; the model being asked over and over for the same
hopeless figure; counts recording text.
"""
import json
import os
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="ppfigrepair-")
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                     # noqa: E402,F401
import test_activation_support                # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)

from fastapi.testclient import TestClient              # noqa: E402
from app.main import app                                # noqa: E402
import app.routers.chat as chat_mod                     # noqa: E402
from app.services import model_router as mr             # noqa: E402
from app.services import figure_repair as fr            # noqa: E402
from app.services.model_router import ModelResult       # noqa: E402
from app.storage.chat_store import ChatRepo             # noqa: E402
from app.storage import db                              # noqa: E402

PASS, FAIL = [], []


def check(name, got, want=True):
    ok = got == want
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"\n         got  {got!r}\n         want {want!r}"))


BAD = "flowgraph TD\n    A[Estate] --> B[Inheritance Tax]\n    B --> C[Beneficiaries]"
GOOD = "flowchart TD\n    A[Estate] --> B[Inheritance Tax]\n    B --> C[Beneficiaries]"
DOC = f"# Plan\n\nIntro.\n\n```mermaid\n{BAD}\n```\n\nMiddle.\n\n```js\n{BAD}\n```\n\nEnd."

print("\n-- finding and replacing a figure ---------------------------------")
fs = fr.fences(DOC)
check("only the mermaid fence is a figure (the js fence holding the same text is not)", [f["kind"] for f in fs], ["mermaid"])
check("start/end bound exactly the figure's text", DOC[fs[0]["start"]:fs[0]["end"]], BAD)
out = fr.replace_figure(DOC, "mermaid", BAD, GOOD)
check("the figure's inside is replaced", out, DOC.replace("```mermaid\n" + BAD, "```mermaid\n" + GOOD))
check("the same text in a js block is untouched", "```js\n" + BAD in out)
check("a figure that is not there gives None", fr.replace_figure(DOC, "mermaid", "flowgraph LR\n X --> Y", "x"), None)
check("the wrong kind gives None", fr.replace_figure(DOC, "chart", BAD, "x"), None)
check("empty text gives None", fr.replace_figure("", "mermaid", BAD, "x"), None)
check("CRLF text still matches", fr.replace_figure(DOC.replace("\n", "\r\n"), "mermaid", BAD, GOOD) is not None)
twice = f"```mermaid\n{BAD}\n```\n\n```mermaid\n{BAD}\n```"
check("an identical figure twice is replaced both times", fr.replace_figure(twice, "mermaid", BAD, GOOD).count(GOOD), 2)
check("a tilde fence is found", fr.replace_figure(f"~~~mermaid\n{BAD}\n~~~", "mermaid", BAD, GOOD), f"~~~mermaid\n{GOOD}\n~~~")
check("an unclosed fence is still found (a stored reply may be cut short)", len(fr.fences(f"```mermaid\n{BAD}")), 1)
check("the digest is stable across line endings and edge whitespace",
      fr.digest("mermaid", BAD), fr.digest("mermaid", "\r\n" + BAD.replace("\n", "\r\n") + "  \n"))
check("the digest differs by kind", fr.digest("mermaid", BAD) != fr.digest("chart", BAD))
check("the digest holds no client text", BAD.split()[0] not in fr.digest("mermaid", BAD))

print("\n-- reading a model's reply ------------------------------------------")
check("a fenced block is taken", fr.extract_block(f"```mermaid\n{GOOD}\n```", "mermaid"), GOOD)
check("text around the fence is ignored", fr.extract_block(f"Sure!\n```mermaid\n{GOOD}\n```\nDone.", "mermaid"), GOOD)
check("a reply with no fence is taken whole", fr.extract_block(GOOD, "mermaid"), GOOD)
check("CANNOT_FIX is no candidate", fr.extract_block("CANNOT_FIX", "mermaid"), "")
check("cannot fix, in other words, is no candidate", fr.extract_block("cannot fix", "mermaid"), "")
check("an empty reply is no candidate", fr.extract_block("  ", "mermaid"), "")

print("\n-- what the model is sent -------------------------------------------------")
msgs = fr.build_messages("mermaid", BAD, "Parse error on line 1", "", "")
user = msgs[1]["content"]
check("a system message and a user message", [m["role"] for m in msgs], ["system", "user"])
check("the user message is the one figure and the parser's complaint", BAD in user and "Parse error on line 1" in user)
check("the system message forbids changing words", "must NOT change" in msgs[0]["content"] and "CANNOT_FIX" in msgs[0]["content"])
second = fr.build_messages("mermaid", BAD, "e1", GOOD + " x", "e2")[1]["content"]
check("a second try carries the first attempt and its complaint, and still the original", GOOD in second and "e2" in second and BAD in second)
check("a chart gets a chart prompt", "JSON" in fr.build_messages("chart", "{}", "", "", "")[0]["content"])

print("\n-- counts, not text -----------------------------------------------------")
check("bump adds one", fr.bump(None, "rules"), {"figure_rule_repaired": 1})
check("bump keeps the other counts", fr.bump({"table_no_blank_line": 2, "figure_dropped": 1}, "dropped"),
      {"table_no_blank_line": 2, "figure_dropped": 2})

print("\n-- stored messages and the endpoints -------------------------------------")
chat_mod._known_model = lambda mid: True
CALLS = []
REPLY = {"text": f"```mermaid\n{GOOD}\n```", "error": None, "boom": False}


def fake_complete(**kw):
    CALLS.append(kw)
    if REPLY["boom"]:
        raise RuntimeError("provider down")
    return ModelResult(text=REPLY["text"], model_id=kw["model_id"], tokens_in=40, tokens_out=25,
                       reasoning_tokens=3, cached_tokens=0, error=REPLY["error"])


mr.router.complete = fake_complete


def figure_events():
    return [dict(r) for r in db.conn().execute("SELECT ok, tokens_in, tokens_out, meta FROM usage_events WHERE event = 'figure.repair' ORDER BY id")]


with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Figure Firm"})
    team = c.get("/api/auth/me").json().get("team_id")
    repo = ChatRepo(team)
    chat_id = c.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    repo.append(chat_id, "user", "draw my estate")
    # a case-bound shape: the document in `content`, everything the model wrote in `raw`, notes in `issues`
    raw = DOC + "\n===ISSUE_SUMMARY===\n\nnotes\n===TRACE===\n\n{}"
    repo.append(chat_id, "assistant", DOC, tokens_in=10, tokens_out=20, raw=raw, issues="Notes with no figure.")
    before = repo.get(chat_id)
    updated_before = before["updated_at"]

    print("\n  -- the repair endpoint")
    body = {"kind": "mermaid", "source": BAD, "error": "No diagram type detected"}
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json=body)
    check("a candidate comes back", (r.status_code, r.json().get("candidate")), (200, GOOD))
    check("the chat's own model was used, at minimal reasoning, with no output ceiling of our own",
          (CALLS[-1]["model_id"], CALLS[-1]["reasoning_effort"], CALLS[-1]["max_tokens"], CALLS[-1]["temperature"]),
          (before["model_id"], "minimal", None, 0.0))
    sent = json.dumps(CALLS[-1]["messages"])
    check("the model was sent the figure and nothing of the conversation", BAD.split("\n")[1].strip() in sent and "draw my estate" not in sent and "Intro." not in sent)
    ev = figure_events()
    check("the use is recorded locally, with counts and no text", len(ev) == 1 and ev[0]["tokens_in"] == 40 and BAD.split()[1] not in (ev[0]["meta"] or ""))
    check("the repair stored nothing by itself", repo.get(chat_id)["messages"][-1]["content"] == DOC)

    r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json={**body, "source": "flowgraph LR\n X --> Y"})
    check("a figure that is not in the chat is not sent to the model", (r.json().get("candidate"), r.json().get("reason"), len(CALLS)), (None, "not_in_chat", 1))
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json={**body, "kind": "svg"})
    check("an unknown kind is refused quietly", (r.status_code, r.json().get("candidate")), (200, None))
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json={**body, "source": "x" * 30000})
    check("an enormous source is refused quietly", (r.status_code, r.json().get("candidate"), len(CALLS)), (200, None, 1))
    check("another chat is a 404", c.post("/api/chat/sessions/nope/figure/repair", json=body).status_code, 404)

    REPLY.update(text="CANNOT_FIX")
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json=body)
    check("a model that says it cannot is 'no candidate', not an error", (r.status_code, r.json().get("candidate")), (200, None))
    REPLY.update(boom=True)
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json=body)
    check("a model that fails is 'no candidate', not an error", (r.status_code, r.json().get("candidate")), (200, None))
    REPLY.update(boom=False, error="rate limited", text="")
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json=body)
    check("an error result from the router is 'no candidate' too", (r.status_code, r.json().get("candidate")), (200, None))
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json=body)
    check("after three tries the model is not asked again for the same figure", (r.json().get("candidate"), r.json().get("reason")), (None, "too_many"))
    REPLY.update(error=None, text=f"```mermaid\n{GOOD}\n```")

    print("\n  -- committing")
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/commit", json={"kind": "mermaid", "original": BAD, "repaired": GOOD, "how": "model"})
    check("a checked repair is stored", (r.status_code, r.json()), (200, {"changed": 1}))
    m = repo.get(chat_id)["messages"][-1]
    check("the document has the repaired figure", GOOD in m["content"] and BAD not in m["content"].split("```js")[0])
    check("raw has it too, so the model stops copying its own mistake", GOOD in m["raw"] and "```mermaid\n" + BAD not in m["raw"])
    check("the js block that held the same text is untouched", "```js\n" + BAD in m["content"])
    check("the notes (no figure) are untouched", m["issues"] == "Notes with no figure.")
    check("everything outside the figure is byte for byte what it was", m["content"].replace(GOOD, BAD, 1) == DOC)
    check("the count is on the message", m["render_issues"], {"figure_model_repaired": 1})
    check("a repair is not activity: the chat does not move in the sidebar", repo.get(chat_id)["updated_at"], updated_before)
    check("tokens totals are unchanged", repo.get(chat_id)["totals"], before["totals"])

    r = c.post(f"/api/chat/sessions/{chat_id}/figure/commit", json={"kind": "mermaid", "original": BAD, "repaired": GOOD, "how": "model"})
    check("committing the same repair again changes nothing", r.json(), {"changed": 0})
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/commit", json={"kind": "mermaid", "original": "flowgraph LR\n X --> Y", "repaired": "flowchart LR\n X --> Y", "how": "rules"})
    check("a figure that is not there changes nothing", r.json(), {"changed": 0})
    check("an empty repair is refused", c.post(f"/api/chat/sessions/{chat_id}/figure/commit", json={"kind": "mermaid", "original": BAD, "repaired": "", "how": "rules"}).status_code, 400)
    check("an unchanged 'repair' is refused", c.post(f"/api/chat/sessions/{chat_id}/figure/commit", json={"kind": "mermaid", "original": BAD, "repaired": BAD, "how": "rules"}).status_code, 400)
    check("an unknown outcome is refused", c.post(f"/api/chat/sessions/{chat_id}/figure/commit", json={"kind": "mermaid", "original": BAD, "repaired": GOOD, "how": "magic"}).status_code, 400)
    check("another chat is a 404", c.post("/api/chat/sessions/nope/figure/commit", json={"kind": "mermaid", "original": BAD, "repaired": GOOD, "how": "rules"}).status_code, 404)

    print("\n  -- giving up on a figure")
    HOPELESS = "flowchart TD\n  A[Start --> B[End]"
    repo.append(chat_id, "assistant", f"Another.\n\n```mermaid\n{HOPELESS}\n```")
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/commit", json={"kind": "mermaid", "original": HOPELESS, "how": "dropped"})
    check("giving up is recorded", (r.status_code, r.json()), (200, {"changed": 0, "recorded": True}))
    last = repo.get(chat_id)["messages"][-1]
    check("the text is NOT changed by giving up", HOPELESS in last["content"])
    check("only a digest and a count are kept, never the text", last["fig_dropped"] == [fr.digest("mermaid", HOPELESS)] and last["render_issues"] == {"figure_dropped": 1} and HOPELESS not in json.dumps({k: v for k, v in last.items() if k not in ("content", "raw", "issues")}))
    c.post(f"/api/chat/sessions/{chat_id}/figure/commit", json={"kind": "mermaid", "original": HOPELESS, "how": "dropped"})
    check("giving up twice counts once", repo.get(chat_id)["messages"][-1]["render_issues"], {"figure_dropped": 1})
    n = len(CALLS)
    r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json={"kind": "mermaid", "source": HOPELESS, "error": "x"})
    check("a figure already given up on is not sent to the model again (a reload costs nothing)", (r.json().get("reason"), len(CALLS)), ("already_tried", n))

    print("\n  -- no model assigned")
    from app.services import task_models as tm
    orig = tm.require_model
    def none_assigned(task, fallback=None):
        raise tm.NotAssigned("none")
    tm.require_model = none_assigned
    try:
        repo.append(chat_id, "assistant", "```mermaid\nflowgraph LR\n Q --> W\n```")
        r = c.post(f"/api/chat/sessions/{chat_id}/figure/repair", json={"kind": "mermaid", "source": "flowgraph LR\n Q --> W", "error": ""})
        check("with no model assigned the answer is still 'no candidate', never an error on the screen", (r.status_code, r.json().get("candidate")), (200, None))
    finally:
        tm.require_model = orig

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
