"""
Telemetry coverage and kit-version stamping.

Run:  python tests/coverage_test.py

Two things are checked, and the second is the one that matters for compliance:

  1. Extraction, document preparation and case-bound chat now report usage, and
     a bound chat turn is distinguishable from an unbound one. Before this,
     extraction and prepare reported nothing and a 172,000-token SoA turn was
     averaged in with a 56-token question.

  2. Every artefact carries the kit version that produced it. "Which kit wrote
     this advice" is the first question in an ASIC compliance review.

Also covers the two 500s found while doing the above: /upload and /extract both
referenced `team_id` while taking no session, so both raised NameError. They were
missed by the teams migration and no test touched them.
"""
import io
import os
import tempfile

_TMP_ROOT = tempfile.mkdtemp(prefix="ppcov-")
os.environ["PP_DATA_ROOT"] = _TMP_ROOT
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")

# Settings module first, environment second — app.core.settings calls
# load_dotenv() on import, so clearing before it runs is undone immediately.
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)
import app.core.settings as _boot                  # noqa: E402
import test_activation_support                # noqa: E402
# The first team is named from the LICENCE now, not from the signup form,
# so the licensed firm name has to be the one this suite asserts against.
test_activation_support.license_this_install("Coverage Firm")

for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)

if str(_boot.DATA_ROOT) != _TMP_ROOT:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient           # noqa: E402
from app.main import app                             # noqa: E402
from app.services import telemetry                   # noqa: E402

PASS, FAIL = [], []
SENT = []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    print(("  ok   " if condition else "  FAIL ") + name +
          (f"  — {detail}" if detail and not condition else ""))


def capture_events():
    """Intercept at record(), so the allowlist and queue still run.

    Patching _send would test less: record() is where the allowlist filters, and
    that filter is the privacy promise. Everything below therefore sees exactly
    what would have left the machine.
    """
    real = telemetry.record

    def spy(event, **fields):
        SENT.append({"event": event, **fields})
        return real(event, **fields)
    telemetry.record = spy
    return real


def events_named(name):
    return [e for e in SENT if e["event"] == name]


def main():
    capture_events()
    with TestClient(app) as client:
        return run(client)


def run(client):
    print("\n-- setup ------------------------------------------------------")
    r = client.post("/api/auth/signup", json={
        "username": "owner", "password": "owner-password-1",
        "display_name": "Owner", "firm_name": "Coverage Firm"})
    check("owner created", r.status_code == 200, r.text)
    team = client.post("/api/auth/teams", json={"name": "Team One"}).json()
    team_id = team.get("team_id")
    check("team created", bool(team_id), str(team))

    adv = client.post("/api/advisors", json={"name": "A. Adviser"})
    check("advisor created", adv.status_code == 200, adv.text)
    advisor_id = (adv.json() or {}).get("advisor_id")

    cl = client.post("/api/clients", json={"display_name": "Test Client",
                                           "advisor_id": advisor_id})
    check("client created", cl.status_code == 200, cl.text[:200])
    client_id = (cl.json() or {}).get("client_id")

    cs = client.post(f"/api/clients/{client_id}/cases",
                     json={"client_id": client_id, "year": "2026",
                           "name": "Case One"})
    check("case created", cs.status_code == 200, cs.text[:200])
    case_id = (cs.json() or {}).get("case_id")

    print("\n-- the two 500s: /upload and /extract took no session ---------")
    # Both referenced team_id with no current_user to derive it from, so every
    # call raised NameError. A parse would never have caught it; a click would.
    up = client.post(f"/api/clients/{client_id}/cases/{case_id}/upload",
                     files={"files": ("notes.txt", io.BytesIO(b"client notes"),
                                      "text/plain")})
    check("POST /upload does not 500", up.status_code < 500, up.text[:200])
    check("POST /upload succeeds", up.status_code == 200, up.text[:200])
    check("the file was stored",
          "notes.txt" in str((up.json() or {}).get("uploaded", [])), up.text[:200])

    ls = client.get(f"/api/clients/{client_id}/cases/{case_id}/uploads")
    check("the upload is listed back",
          "notes.txt" in str((ls.json() or {}).get("files", [])), ls.text[:200])

    ex = client.post(f"/api/clients/{client_id}/cases/{case_id}/extract",
                     data={"model_id": "openrouter:z-ai/glm-5.2"})
    # No API key here, so the model call fails — that is fine and expected. What
    # must NOT happen is a 500 from an undefined name before it even tries.
    check("POST /extract does not 500 (NameError is gone)",
          ex.status_code < 500, ex.text[:300])

    print("\n-- an unauthenticated request cannot upload -------------------")
    anon = TestClient(app)
    r = anon.post(f"/api/clients/{client_id}/cases/{case_id}/upload",
                  files={"files": ("x.txt", io.BytesIO(b"x"), "text/plain")})
    check("signed-out upload is refused (401)", r.status_code == 401, r.text[:160])

    print("\n-- extraction now reports ------------------------------------")
    runs = events_named("extraction.run")
    check("extraction.run was reported", len(runs) >= 1,
          f"events seen: {[e['event'] for e in SENT]}")
    if runs:
        e = runs[-1]
        # Not team_id: an owner who has not picked a team resolves to the
        # OLDEST one, which since the first-run fix is the team signup
        # creates — not the one added below it. What matters for telemetry
        # is that a real team travels, not which of the firm's teams it is.
        firm_teams = {t["team_id"] for t in client.get("/api/auth/teams").json()}
        check("it carries a real team of this firm",
              e.get("team_id") in firm_teams, f'{e.get("team_id")} not in {firm_teams}')
        check("it carries the user and role",
              bool(e.get("user_id")) and e.get("role") == "owner", str(e)[:160])
        check("it carries a duration", isinstance(e.get("ms"), int), str(e)[:160])
        check("it records the failure rather than claiming success",
              e.get("ok") is False, str(e)[:160])
        check("no file name travels with it",
              "notes.txt" not in str(e), str(e)[:200])

    print("\n-- document preparation now reports --------------------------")
    with client.stream("GET", f"/api/clients/{client_id}/cases/{case_id}/prepare/stream") as s:
        for _ in s.iter_lines():
            pass
    preps = events_named("prepare.run")
    check("prepare.run was reported", len(preps) >= 1,
          f"events seen: {[e['event'] for e in SENT]}")
    if preps:
        e = preps[-1]
        check("prepare reports no model and no tokens",
              "model" not in e and not e.get("tokens_in"), str(e)[:160])
        check("prepare reports a duration", isinstance(e.get("ms"), int), str(e)[:160])

    print("\n-- bound and unbound chat are told apart ---------------------")
    # THE MODEL LAYER IS STUBBED, NOT THE TELEMETRY. Without an API key the
    # catalog is empty, so /send correctly refuses with "unknown model" before
    # spending anything — which means no turn happens and nothing is reported.
    # Replacing the model call with a fake completion is the smallest stub that
    # lets the real handler, the real branch and the real record() run.
    import app.routers.chat as chat_mod
    from app.services import model_router as mr

    real_known = chat_mod._known_model
    real_stream = mr.router.stream
    real_soa_res = chat_mod.run_gateway.system_prompt
    chat_mod._known_model = lambda mid: True
    # The kit is stubbed too. There are no local kits and no kit service here, so
    # a bound turn correctly refuses with 503 — which is the fix verified just
    # above, and also means the bound branch never runs. A stub kit lets the
    # branch execute; it is not the thing under test.
    chat_mod.run_gateway.system_prompt = lambda purpose: "STUB SOA RES"

    def fake_stream(**kwargs):
        # Shape copied from what model_router actually yields: a "done" event
        # carries the counts, not a separate "usage" one. Getting this wrong made
        # the turn report zero tokens, which is exactly the kind of quietly wrong
        # number this whole change exists to eliminate.
        yield {"type": "delta", "text": "stub answer"}
        yield {"type": "done", "text": "stub answer", "tokens_in": 1234,
               "tokens_out": 56, "reasoning_tokens": 0, "cached_tokens": 0,
               "finish_reason": "stop"}
    mr.router.stream = fake_stream

    try:
        ch = client.post("/api/chat/sessions",
                         json={"model_id": "openrouter:z-ai/glm-5.2"})
        check("an unbound chat can be created", ch.status_code == 200, ch.text[:200])
        chat_id = (ch.json() or {}).get("chat_id")
        if chat_id:
            with client.stream("POST", f"/api/chat/sessions/{chat_id}/send",
                               json={"message": "hello"}) as s:
                for _ in s.iter_lines():
                    pass
            check("an unbound turn reports as chat.message",
                  len(events_named("chat.message")) >= 1,
                  f"events seen: {[e['event'] for e in SENT]}")
            check("an unbound turn is NOT reported as soa.chat",
                  len(events_named("soa.chat")) == 0,
                  str(events_named("soa.chat"))[:160])
            unbound = events_named("chat.message")
            if unbound:
                check("the unbound turn carries no resource version",
                      unbound[-1].get("res_version") is None, str(unbound[-1])[:160])

        # Now bind a case. It needs an approved CCM, so write one first —
        # _case_context refuses a case without one, and that refusal is correct.
        client.put(f"/api/clients/{client_id}/cases/{case_id}/ccm",
                   json={"ccm": {"client": {"name": "redacted"}, "_stub": True}})
        bound = client.post("/api/chat/sessions",
                            json={"model_id": "openrouter:z-ai/glm-5.2",
                                  "case_id": case_id})
        if bound.status_code == 200:
            bid = bound.json()["chat_id"]
            with client.stream("POST", f"/api/chat/sessions/{bid}/send",
                               json={"message": "draft the SoA"}) as s:
                for _ in s.iter_lines():
                    pass
            check("a case-bound turn reports as soa.chat",
                  len(events_named("soa.chat")) >= 1,
                  f"events seen: {[e['event'] for e in SENT]}")
            sb = events_named("soa.chat")
            if sb:
                check("the bound turn still carries token counts",
                      sb[-1].get("tokens_in") == 1234, str(sb[-1])[:160])
                check("no case id or client name travels with it",
                      case_id not in str(sb[-1]) and "Test Client" not in str(sb[-1]),
                      str(sb[-1])[:200])
        else:
            check("a case-bound chat could be created", False,
                  bound.text[:200])
    finally:
        # Put the real functions back, so everything after this exercises the
        # actual code path rather than the stub.
        chat_mod._known_model = real_known
        mr.router.stream = real_stream
        chat_mod.run_gateway.system_prompt = real_soa_res

    print("\n-- an unavailable resource is a 503, not a 500 --------------------")
    # With the stub removed there is no kit, which is exactly a firm whose
    # licence lapsed or whose internet dropped. It used to raise ResUnavailable
    # uncaught: a stack trace in the browser.
    chat_mod._known_model = lambda mid: True
    try:
        b2 = client.post("/api/chat/sessions",
                         json={"model_id": "openrouter:z-ai/glm-5.2",
                               "case_id": case_id})
        if b2.status_code == 200:
            r = client.post(f"/api/chat/sessions/{b2.json()['chat_id']}/send",
                            json={"message": "draft it"})
            check("a missing resource does not 500", r.status_code != 500, r.text[:200])
            check("it answers 503", r.status_code == 503, f"{r.status_code} {r.text[:160]}")
            check("the message explains what is unavailable",
                  "resource is unavailable" in r.text, r.text[:200])
    finally:
        chat_mod._known_model = real_known

    print("\n-- the allowlist still holds on the new events ---------------")
    allowed = telemetry.EVENT_FIELDS
    leaked = sorted({k for e in SENT for k in e if k not in allowed})
    check("no new event introduced a field outside the allowlist",
          not leaked, f"unlisted: {leaked}")
    blob = str(SENT)
    for secret in ("Test Client", "Case One", "notes.txt", "hello", "A. Adviser"):
        check(f"'{secret}' never appears in any event", secret not in blob)

    print("\n-- coverage is declared honestly -----------------------------")
    d = telemetry.diagnose()
    reported = set(d.get("reporting_events") or [])
    check("extraction.run is declared", "extraction.run" in reported, str(reported))
    check("prepare.run is declared", "prepare.run" in reported, str(reported))
    check("soa.chat is declared", "soa.chat" in reported, str(reported))
    # Everything actually emitted must be declared, or the settings page tells a
    # firm an operation does not report when it does.
    emitted = {e["event"] for e in SENT}
    check("every emitted event is declared on the page",
          emitted <= reported, f"emitted but undeclared: {sorted(emitted - reported)}")

    print("\n-- resource stamping ---------------------------------------------")
    # No kit service is configured here, so the version is unknown — the point
    # is that the FIELD is present and the run was not discarded over it.
    rec = client.get(f"/api/clients/{client_id}/cases/{case_id}/extraction").json()
    if rec.get("exists"):
        check("the extraction record names its resource", rec.get("resource") == "comprehension",
              str({k: v for k, v in rec.items() if k.startswith("resource")}))
        check("a res_version field is present even when unknown",
              "res_version" in rec,
              str({k: v for k, v in rec.items() if k.startswith("resource")}))
        check("an unreadable resource did not discard the extraction",
              "ok" in rec, str(rec)[:160])
    else:
        check("an extraction record was written", False, "no record at all")

    from app.routers.extraction import _res_stamp
    stamp = _res_stamp("comprehension")
    check("_res_stamp never raises", isinstance(stamp, dict), str(stamp))
    check("_res_stamp always names the resource", stamp.get("resource") == "comprehension",
          str(stamp))
    check("_res_stamp reports why a version is missing",
          stamp.get("res_version") is not None or "res_error" in stamp, str(stamp))

    print("\n-- nothing else broke ---------------------------------------")
    for path in ("/health", "/config", "/health/telemetry", "/api/auth/me",
                 "/api/clients", "/api/advisors", "/api/chat/sessions",
                 f"/api/clients/{client_id}/cases",
                 f"/api/clients/{client_id}/cases/{case_id}/uploads",
                 f"/api/clients/{client_id}/cases/{case_id}/prepare",
                 f"/api/clients/{client_id}/cases/{case_id}/selection"):
        rr = client.get(path)
        check(f"GET {path} -> {rr.status_code}", rr.status_code < 500, rr.text[:120])

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        for f in FAIL:
            print("  -", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
