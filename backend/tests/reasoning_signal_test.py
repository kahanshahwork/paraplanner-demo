"""The model's reasoning never reaches the browser -- only THAT it is reasoning.

    python tests/reasoning_signal_test.py

WHY. Extraction, the initial review and the chat (SoA drafts included) used to send
the model's reasoning text to the screen. It shows how ParaIQ works underneath and
helps no adviser. From 0.7.22 the browser gets a text-free signal: the first one
the moment reasoning starts (the proof the request reached the model), then at most
one a second. Errors are still sent in full.

Each pipeline is driven end to end through the real routes with a fake model that
"thinks" a secret phrase hundreds of times, and the whole response the browser
receives is searched for it.

TO PROVE IT CATCHES THE BUG: in routers/chat.py put back
    yield f"data: {_json.dumps({'reasoning': ev['text']})}\\n\\n"
and the chat checks fail.
"""
import io
import json
import os
import re
import tempfile
import time
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="ppreason-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                       # noqa: E402
import test_activation_support                           # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)

from fastapi.testclient import TestClient                # noqa: E402
from app.main import app                                  # noqa: E402
from app.services import model_router, extraction as xs, readiness as rd   # noqa: E402
from app.services.reasoning_signal import ReasoningSignal  # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f"\n         {str(detail)[:300]}" if detail else ""))


SECRET = "SECRET-CHAIN-OF-THOUGHT-about-the-kit-and-schema"

print("\n-- the signal itself -----------------------------------------------")
s = ReasoningSignal(every=0.2)
check("the first chunk signals at once", s.due())
check("…the next ones within the interval do not", not s.due() and not s.due())
time.sleep(0.25)
check("…and one does again after it", s.due())

PIC = {"subjects": [{"subject_id": "s1", "display_name": "Alex"}],
       "documents": [{"doc_id": "d1", "filename": "factfind.xlsx"}],
       "areas": [{"area_id": "a1", "label": "Income", "parameters": [
           {"param_id": "p1", "label": "Salary", "value": 90000, "status": "established",
            "provenance": [{"doc_id": "d1", "page": 1, "excerpt": "x"}]}]}],
       "narratives": [], "observations": []}
answer = {"text": json.dumps(PIC)}


def thinking_stream(**kw):
    for i in range(300):
        yield {"type": "reasoning", "text": f"{SECRET} step {i}. "}
    yield {"type": "delta", "text": answer["text"]}
    yield {"type": "done", "text": answer["text"], "tokens_in": 100, "tokens_out": 50,
           "reasoning_tokens": 3000, "finish_reason": "stop"}


def failing_stream(**kw):
    yield {"type": "reasoning", "text": SECRET}
    yield {"type": "error", "error": "429: Provider returned error [provider: Example] rate limit reached"}


xs.comprehension_system_prompt = lambda: "test system prompt"
rd.readiness_system_prompt = lambda: "test review prompt"
rd.res_info = lambda: {"chars": 18}
rd._est_tokens_of_res.cache_clear()
model_router.router.stream = thinking_stream


def events(text):
    return [json.loads(f[5:]) for f in text.split("\n\n") if f.startswith("data:")
            and f[5:].strip() not in ("", "[DONE]")]


with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner"})
    adv = c.post("/api/advisors", json={"name": "Ann"}).json()["advisor_id"]
    cid = c.post("/api/clients", json={"display_name": "Alex", "advisor_id": adv}).json()["client_id"]
    case = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": "FY"}).json()["case_id"]
    base = f"/api/clients/{cid}/cases/{case}"
    from openpyxl import Workbook
    wb = Workbook(); wb.active["A1"] = "Fact find. Salary $90,000."
    buf = io.BytesIO(); wb.save(buf)
    c.post(f"{base}/upload", files={"files": ("factfind.xlsx", buf.getvalue(),
           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    prep = c.post(f"{base}/prepare").json()
    c.put(f"{base}/selection", json={"selected": [it["id"] for it in prep.get("items", [])]})

    print("\n-- extraction ------------------------------------------------------")
    r = c.get(f"{base}/extract-stream")
    ev = events(r.text)
    check("the extraction still completes", any(e.get("type") == "complete" and e.get("ok") for e in ev),
          r.text[-300:])
    check("no reasoning text reaches the browser", SECRET not in r.text)
    thinking = [e for e in ev if e.get("type") == "reasoning"]
    check("the screen is told the model is reasoning", len(thinking) >= 1)
    check("…with no text in the signal", all(set(e) == {"type"} for e in thinking), thinking[:2])
    check("…and not once per chunk (300 chunks)", len(thinking) <= 5, len(thinking))

    print("\n-- initial review --------------------------------------------------")
    r = c.get(f"{base}/review/stream")
    ev = events(r.text)
    check("no reasoning text reaches the browser", SECRET not in r.text, r.text[:200])
    thinking = [e for e in ev if e.get("type") == "reasoning"]
    check("the screen is told the model is reasoning", len(thinking) >= 1, [e.get("type") for e in ev])
    check("…with no text in the signal", all(set(e) == {"type"} for e in thinking), thinking[:2])

    print("\n-- chat (and SoA drafts, which are case-bound chats) --------------")
    import app.routers.chat as chat_mod
    chat_mod._known_model = lambda mid: True
    chat_id = c.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    with c.stream("POST", f"/api/chat/sessions/{chat_id}/send",
                  json={"message": "hello", "run_id": "rs-1"}) as st:
        body = "".join(chunk for chunk in st.iter_text())
    check("no reasoning text reaches the browser", SECRET not in body, body[:200])
    signals = [e for e in events(body) if "reasoning" in e]
    check("the screen is told the model is reasoning", len(signals) >= 1, body[:300])
    check("…as a bare flag", all(e == {"reasoning": True} for e in signals), signals[:2])
    stored = json.dumps(c.get(f"/api/chat/sessions/{chat_id}").json())
    check("…and none is stored with the chat", SECRET not in stored)

    print("\n-- errors are still shown in full ----------------------------------")
    model_router.router.stream = failing_stream
    chat2 = c.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    with c.stream("POST", f"/api/chat/sessions/{chat2}/send",
                  json={"message": "hello", "run_id": "rs-2"}) as st:
        body = "".join(chunk for chunk in st.iter_text())
    check("a chat error reaches the screen with its detail", "rate limit reached" in body, body[-300:])
    check("…without the reasoning before it", SECRET not in body)
    r = c.get(f"{base}/extract-stream")
    check("an extraction error reaches the screen with its detail", "rate limit reached" in r.text, r.text[-300:])
    check("…without the reasoning before it", SECRET not in r.text)

print("\n-- no other route forwards reasoning text ---------------------------")
# Anything outside the model router that yields a reasoning event WITH text would put
# the model's thinking back on the wire. Checked over the whole backend, so a new
# route cannot quietly bring it back.
root = Path(_paths.__file__).resolve().parent.parent / "app"
offenders = []
for f in root.rglob("*.py"):
    if f.name == "model_router.py":
        continue
    src = f.read_text(encoding="utf-8")
    for m in re.finditer(r"yield[^\n]*reasoning[^\n]*(ev\[['\"]text['\"]\]|ev\.get\(['\"]text)", src):
        offenders.append(f"{f.name}: {m.group(0)[:100]}")
check("only the model router handles reasoning text", not offenders, offenders)

print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
