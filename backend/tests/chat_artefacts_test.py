"""
A case-bound reply is three artefacts; only the client's document reaches the chat.

Run:  python tests/chat_artefacts_test.py

WHAT WAS WRONG. The model writes the client's document, then ===ISSUE_SUMMARY===
and the adviser's notes, then ===TRACE=== and a JSON record. artefact_split.py
existed to keep the last two out of the chat, but nothing called it, so the whole
reply — separators, adviser notes, the raw trace — was streamed to the chat pane,
stored as the message, and would have been exported to Word as the client's
Statement of Advice.

WHAT THIS PINS. The split happens on the wire (a separator cut across chunks does
not leak); the stored message is the document alone; the adviser notes are kept
beside it; the model is still sent its own earlier turns EXACTLY as it wrote them
(a split for display must not change what the model sees); and an unbound chat is
not touched at all.
"""
import json
import os
import tempfile

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="ppartefacts-")
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                     # noqa: E402,F401
import test_activation_support                # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)

from fastapi.testclient import TestClient              # noqa: E402
from app.main import app                                # noqa: E402

PASS, FAIL = [], []


def check(name, got, want=True):
    ok = got == want
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"  — got {got!r}, wanted {want!r}"))


DOC = "# Statement of Advice\n\n| Cover | Premium |\n|---|---|\n| Life | $598.00 |\n\nWe recommend the package."
ISS = "1. **Occupation.** Re-quote before applying.\n2. Date of birth conflict."
TRACE = '{"sections":[{"heading":"Scope of Advice","written":true}]}'
FULL = f"{DOC}\n===ISSUE_SUMMARY===\n\n{ISS}\n\n===TRACE===\n\n{TRACE}\n"


def chunks(text, n):
    # Cut every n characters: separators WILL straddle chunk boundaries.
    return [text[i:i + n] for i in range(0, len(text), n)]


import app.routers.chat as chat_mod                     # noqa: E402
from app.services import model_router as mr             # noqa: E402
from app.storage.chat_store import ChatRepo             # noqa: E402

chat_mod._known_model = lambda mid: True
chat_mod._case_context = lambda case_id, team_id, purpose="soa": ("RES", "CCM")
seen_messages = []
EVENTS = []                                   # the last turn's events, in order


def make_stream(text, size):
    def fake(**kw):
        seen_messages.append(kw["messages"])
        for c in chunks(text, size):
            yield {"type": "delta", "text": c}
        yield {"type": "done", "text": text, "tokens_in": 10, "tokens_out": 20,
               "reasoning_tokens": 0, "cached_tokens": 0, "finish_reason": "stop"}
    return fake


def run_turn(c, chat_id, message):
    with c.stream("POST", f"/api/chat/sessions/{chat_id}/send",
                  json={"message": message}) as s:
        body = "".join(s.iter_text())
    shown, done = "", None
    EVENTS.clear()
    for frame in body.split("\n\n"):
        if frame.startswith("data:") and "[DONE]" not in frame:
            o = json.loads(frame[5:])
            EVENTS.append(o)
            shown += o.get("delta", "")
            done = o.get("done", done)
    return body, shown, done


with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Artefact Firm"})
    me = c.get("/api/auth/me").json()
    team = me.get("team_id")

    print("\n-- a case-bound turn ---------------------------------------")
    chat_id = c.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    ChatRepo(team).update(chat_id, {"case_id": "case-1"})

    for size in (1, 3, 7, 19, 4000):
        mr.router.stream = make_stream(FULL, size)
        body, shown, done = run_turn(c, chat_id, f"draft it ({size})")
        # The done event legitimately carries the adviser notes; the STREAMED TEXT
        # (what the chat pane prints as it arrives) must not.
        check(f"[{size}] nothing after the document is streamed",
              "===" not in shown and "Occupation" not in shown and '"sections"' not in shown)
        check(f"[{size}] the streamed text is the document",
              shown.strip(), DOC.strip())
        check(f"[{size}] the done event carries the document and the notes",
              (done or {}).get("document") == DOC and (done or {}).get("issues") == ISS)

    msgs = c.get(f"/api/chat/sessions/{chat_id}").json()["messages"]
    replies = [m for m in msgs if m["role"] == "assistant"]
    check("stored message content is the document alone", replies[-1]["content"], DOC)
    check("the adviser notes are stored beside it", replies[-1].get("issues"), ISS)
    check("the model's own words are kept whole", replies[-1].get("raw"), FULL)

    print("\n-- the model still sees its own turns as it wrote them -----")
    seen_messages.clear()
    mr.router.stream = make_stream(FULL, 50)
    run_turn(c, chat_id, "now change the premium")
    sent = seen_messages[-1]
    earlier = [m["content"] for m in sent if m["role"] == "assistant"]
    check("history carries the full text, trace and all", earlier and earlier[-1], FULL)

    print("\n-- regenerate reads history the same way --------------------")
    seen_messages.clear()
    mr.router.stream = make_stream(FULL, 50)
    with c.stream("POST", f"/api/chat/sessions/{chat_id}/regenerate", json={}) as s:
        "".join(s.iter_text())
    earlier = [m["content"] for m in seen_messages[-1] if m["role"] == "assistant"]
    check("regenerate also sends the model's own full text", earlier and earlier[-1], FULL)

    print("\n-- a model that does not separate anything ------------------")
    chat2 = c.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    ChatRepo(team).update(chat2, {"case_id": "case-1"})
    plain = "Just a plain answer with a | pipe."
    mr.router.stream = make_stream(plain, 5)
    body, shown, done = run_turn(c, chat2, "hi")
    m2 = [m for m in c.get(f"/api/chat/sessions/{chat2}").json()["messages"] if m["role"] == "assistant"][0]
    check("whole text shown", shown, plain)
    check("stored whole, no raw or issues fields", ("raw" in m2 or "issues" in m2), False)


    print("\n-- the adviser notes are being written: the browser is told ----")
    # After the document the notes and trace are held back, so for a minute or more
    # nothing arrived and the screen sat on the document's last character with a
    # blinking cursor. A `phase` event says what is happening — and not before.
    mr.router.stream = make_stream(FULL, 7)
    body, shown, done = run_turn(c, chat_id, "phase check")
    kinds = ["phase" if "phase" in e else "delta" if "delta" in e else "done" if "done" in e else "other" for e in EVENTS]
    check("a phase event is sent for the notes", "phase" in kinds, True)
    check("it says notes", [e["phase"] for e in EVENTS if "phase" in e][0], "notes")
    first_phase = kinds.index("phase")
    check("never before the document is complete: every character of it precedes the first phase",
          "".join(e.get("delta", "") for e in EVENTS[:first_phase]).strip(), DOC.strip())
    check("nothing of the notes or trace rides in the phase event",
          all(set(e) <= {"phase", "chars"} for e in EVENTS if "phase" in e), True)
    check("the document still reaches the browser whole", shown.strip(), DOC.strip())
    check("the phase events are rate-limited, not one per chunk",
          kinds.count("phase") <= 2, True)
    # a slow notes phase keeps proving it is alive
    real_time = chat_mod._time.time
    tick = {"t": 1000.0}
    chat_mod._time.time = lambda: tick.__setitem__("t", tick["t"] + 3.0) or tick["t"]
    try:
        mr.router.stream = make_stream(FULL, 7)
        run_turn(c, chat_id, "slow")
    finally:
        chat_mod._time.time = real_time
    beats = [e for e in EVENTS if "phase" in e]
    check("with a slow model the heartbeat repeats", len(beats) >= 3, True)
    check("and counts what has been written, so it only grows",
          [b["chars"] for b in beats] == sorted(b["chars"] for b in beats) and beats[-1]["chars"] > beats[0]["chars"], True)
    mr.router.stream = make_stream(plain, 5)
    run_turn(c, chat2, "no separators")
    check("a model that does not separate sends no phase", any("phase" in e for e in EVENTS), False)

    print("\n-- an unbound chat is untouched ----------------------------")
    chat3 = c.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    odd = "text with ===TRACE=== inside it, which a plain chat must keep"
    mr.router.stream = make_stream(odd, 4)
    body, shown, done = run_turn(c, chat3, "hi")
    check("an unbound chat sends no phase either", any("phase" in e for e in EVENTS), False)
    m3 = [m for m in c.get(f"/api/chat/sessions/{chat3}").json()["messages"] if m["role"] == "assistant"][0]
    check("unbound reply streams whole", shown, odd)
    check("unbound reply stored whole", m3["content"], odd)

    print("\n-- a reply with a malformed table is stored whole and flagged -")
    chat4 = c.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    broken = "**3. Put your estate planning documents in place**\n| Part | Detail |\n|---|\n| a | b |\n| c | d |"
    mr.router.stream = make_stream(broken, 6)
    body, shown, done = run_turn(c, chat4, "strategy")
    m4 = [m for m in c.get(f"/api/chat/sessions/{chat4}").json()["messages"] if m["role"] == "assistant"][0]
    check("the text is stored exactly as the model wrote it (the screen repairs, the store does not)",
          m4["content"], broken)
    check("the repair it needed is recorded", (m4.get("render_issues") or {}).get("table_delimiter_mismatch"), 1)
    mr.router.stream = make_stream("| A | B |\n|---|---|\n| 1 | 2 |", 6)
    run_turn(c, chat4, "valid")
    m5 = [m for m in c.get(f"/api/chat/sessions/{chat4}").json()["messages"] if m["role"] == "assistant"][-1]
    check("a valid table records nothing", "render_issues" in m5, False)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
