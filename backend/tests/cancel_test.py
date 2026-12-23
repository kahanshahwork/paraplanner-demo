"""
Stopping a run that is already under way.

Run:  python tests/cancel_test.py

WHAT WAS WRONG. The Stop button called AbortController.abort(), which tears
down the browser's fetch and nothing else. The endpoints are sync generators
run in a thread pool, and a blocking thread cannot be cancelled from outside —
so the generator carried on, the provider kept producing tokens, and the firm
kept paying for an answer nobody would ever see. Extraction and Initial Review
had no Stop button at all, and those are the runs worth stopping: 106s and 577s
on this install's own numbers.
"""
import os
import sys
import tempfile
import threading
import time

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="ppcancel-")
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)
import app.core.settings as _boot                     # noqa: E402
import test_activation_support                # noqa: F401,E402  (licenses this install)
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)

from fastapi.testclient import TestClient              # noqa: E402
from app.main import app                                # noqa: E402
from app.services import cancel                         # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name +
          (f"  — {detail}" if detail and not cond else ""))


print("\n-- the token itself ------------------------------------------")
t = cancel.begin("run-1", "usr_a", "Extraction")
check("a named run is cancellable", t is not None)
check("it starts uncancelled", t.cancelled() is False)
check("cancelling sets it", cancel.cancel("run-1", "usr_a") and t.cancelled())

check("an unnamed run gets no token", cancel.begin(None, "usr_a", "x") is None,
      "None, not a token that never fires — a silent no-op is worse than none")

t2 = cancel.begin("run-2", "usr_a", "Review")
# A shared machine has several people signed in. One adviser stopping another's
# ten-minute review by mistake is a real way to lose work.
check("someone else cannot cancel it", cancel.cancel("run-2", "usr_b") is False)
check("and it is still running", t2.cancelled() is False)
check("its owner can", cancel.cancel("run-2", "usr_a") is True)

cancel.end("run-2")
check("a finished run cannot be cancelled again",
      cancel.cancel("run-2", "usr_a") is False)

print("\n-- through the API ------------------------------------------")
with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner",
                                     "password": "owner-password-1",
                                     "display_name": "Owner",
                                     "firm_name": "Cancel Firm"})
    me = c.get("/api/auth/me").json()

    tok = cancel.begin("api-run", me["user_id"], "Chat reply")
    listed = c.get("/api/chat/runs").json()["runs"]
    check("a running job is listed", any(r["run_id"] == "api-run" for r in listed),
          str(listed))

    r = c.post("/api/chat/runs/api-run/cancel")
    check("the owner can cancel it", r.status_code == 200, r.text[:160])
    check("the token fired", tok.cancelled() is True)

    # Cancelling twice while it is still winding down is idempotent and
    # answers 200 — the run has not gone yet. It is only unknown once the
    # generator's finally has called end().
    r = c.post("/api/chat/runs/api-run/cancel")
    check("cancelling twice is harmless", r.status_code == 200, r.text[:160])

    cancel.end("api-run")                     # what the generator does on exit
    r = c.post("/api/chat/runs/api-run/cancel")
    check("once finished, it is 404", r.status_code == 404, r.text[:160])
    r = c.post("/api/chat/runs/never-existed/cancel")
    # Unknown, finished and someone else's all answer the same, so a run id
    # cannot be probed for existence.
    check("an unknown run is also 404", r.status_code == 404, r.text[:160])

    print("\n-- a cancelled chat turn is kept and counted ----------------")
    import app.routers.chat as chat_mod
    from app.services import model_router as mr
    from app.services import telemetry
    real_known, real_stream = chat_mod._known_model, mr.router.stream
    chat_mod._known_model = lambda mid: True

    sent = []
    real_record = telemetry.record
    telemetry.record = lambda ev, **f: (sent.append({"event": ev, **f}),
                                        real_record(ev, **f))[1]

    # Stop is pressed once the reply is under way, and "stopped early" is counted in chunks
    # rather than timed: a busy PC is slow, and that says nothing about whether it stopped.
    under_way, produced = threading.Event(), []

    def slow_stream(**kw):
        # Long enough that the cancel lands mid-stream, as it would in life.
        for i in range(600):
            produced.append(i)
            if i == 3:
                under_way.set()
            yield {"type": "delta", "text": f"part {i} "}
            time.sleep(0.05)
        yield {"type": "done", "text": "never reached", "tokens_in": 900,
               "tokens_out": 400, "reasoning_tokens": 0, "cached_tokens": 0,
               "finish_reason": "stop"}
    mr.router.stream = slow_stream

    try:
        chat_id = c.post("/api/chat/sessions",
                         json={"model_id": "openrouter:x/y"}).json()["chat_id"]
        rid = "chat-run-1"
        threading.Thread(target=lambda: under_way.wait(60) and c.post(f"/api/chat/runs/{rid}/cancel"),
                         daemon=True).start()
        with c.stream("POST", f"/api/chat/sessions/{chat_id}/send",
                      json={"message": "hello", "run_id": rid}) as s:
            body = "".join(chunk for chunk in s.iter_text())

        check("the stream stopped early", len(produced) < 300,
              f"{len(produced)} of 600 chunks were produced")
        check("the client is told it was cancelled", '"cancelled"' in body,
              body[-200:])

        msgs = c.get(f"/api/chat/sessions/{chat_id}").json().get("messages", [])
        reply = [m for m in msgs if m["role"] == "assistant"]
        check("the partial answer was saved", len(reply) == 1, str(msgs)[:200])
        check("marked as cancelled, not finished",
              reply and reply[0].get("finish_reason") == "cancelled",
              str(reply)[:200])
        check("the partial text is really partial",
              reply and "part 0" in reply[0]["content"]
              and "never reached" not in reply[0]["content"],
              str(reply)[:160])

        ev = [e for e in sent if e["event"] in ("chat.message", "soa.chat")]
        check("usage was still reported", len(ev) == 1, str(sent)[:200])
        # The tokens were produced and billed before anyone pressed stop.
        # Dropping the run would understate what the work actually cost.
        check("recorded as a failure with a reason",
              ev and ev[-1].get("ok") is False and ev[-1].get("error") == "cancelled",
              str(ev)[:200])
    finally:
        chat_mod._known_model = real_known
        mr.router.stream = real_stream
        telemetry.record = real_record

print("\n-- the endpoints accept a run id ----------------------------")
import inspect                                          # noqa: E402
import app.routers.readiness as rd                      # noqa: E402
import app.routers.extraction as ex                     # noqa: E402
check("review/stream takes run_id", "run_id" in inspect.signature(rd.stream_review).parameters)
check("extract/stream takes run_id", "run_id" in inspect.signature(ex.extract_stream).parameters)
src = inspect.getsource(ex.extract_stream)
check("a cancelled extraction restores the case status",
      'update(client_id, case_id, {"status": "created"})' in src,
      "otherwise the case reads 'extracting' forever")

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
