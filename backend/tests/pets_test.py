"""
The desktop pets' server side: what is running, how it ended, who may see it.

Run:  python tests/pets_test.py

WHAT THIS GUARDS
  * a pet exists for every kind of run and ENDS in the right way (done / failed /
    stopped) - a pet that says "done" for a run that failed is worse than no pet;
  * the pet carries the case's name, not an id;
  * the overlay's feed is for the overlay only: no token, a wrong token, or a
    request from the office network gets "not found" (names stay on this PC);
  * only this PC may change the pet settings;
  * a pet can NEVER break a run: the tracker swallows its own errors.

NOT PROVEN HERE: anything drawn on a Windows screen (see overlay_test.py for the
drawing and the window logic, and the "not proven" list in the changelog).
"""
import json
import os
import sys
import tempfile
import time

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="pppets-")
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                     # noqa: E402,F401
import test_activation_support                        # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)

from fastapi.testclient import TestClient              # noqa: E402
from app.main import app                                # noqa: E402
from app.services import activity, pets_prefs, fleet    # noqa: E402
import app.routers.pets as pets_mod                     # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


print("\n-- the tracker ------------------------------------------------")
activity.reset()
k = activity.start("u1", "Chat reply", local=True)
snap = activity.snapshot()
check("a started run is listed as working", len(snap) == 1 and snap[0]["state"] == "working" and snap[0]["seconds"] is not None, str(snap))
check("an unnamed, case-less run is a general chat", snap[0]["name"] == "General chat" and snap[0]["page"] == "/chat", str(snap))
activity.finish(k, "done")
snap = activity.snapshot()
check("finishing keeps it listed, as done, with no running timer",
      snap[0]["state"] == "done" and snap[0]["seconds"] is None and snap[0]["ended_ago"] == 0, str(snap))
activity.finish(k, "failed")
check("an ending is final (a second finish does not change it)", activity.snapshot()[0]["state"] == "done")
activity.finish(None, "done")
activity.finish("no-such-key", "done")
check("finishing nothing, or an unknown run, is harmless", True)

k2 = activity.start("u1", "Extraction", local=True)
activity.finish(k2, "exploded")
check("an unknown ending counts as a failure, not a success", [s for s in activity.snapshot() if s["id"] == k2][0]["state"] == "failed")

activity.reset()
a = activity.start("u1", "Chat reply", local=True)
b = activity.start("u2", "Chat reply", local=False)
check("a run from another PC is not shown on this PC's screen",
      [s["id"] for s in activity.snapshot(local_only=True)] == [a])
check("... but exists", len(activity.snapshot(local_only=False)) == 2)
hid = activity.snapshot(local_only=False, hide_names=True)
check("hidden names become Case 1, Case 2 in the order they started", [s["name"] for s in hid] == ["Case 1", "Case 2"], str(hid))

print("\n-- how a run's record maps to an ending -----------------------")
check("ok -> done", activity.outcome_of({"ok": True}) == "done")
check("cancelled -> stopped", activity.outcome_of({"ok": False, "error": "cancelled"}) == "stopped")
check("an error -> failed", activity.outcome_of({"ok": False, "error": "boom"}) == "failed")
check("nothing recorded (the tab was closed) -> stopped, not failed", activity.outcome_of({}) == "stopped")

print("\n-- old runs are forgotten -------------------------------------")
activity.reset()
k = activity.start("u1", "Review", local=True)
activity.finish(k, "done")
activity._runs[k]["ended"] -= activity.KEEP_ENDED_SECONDS + 5
check("an ended run is dropped after its keep time", activity.snapshot() == [])
k = activity.start("u1", "Review", local=True)
activity._runs[k]["started"] -= activity.MAX_RUNNING_SECONDS + 5
check("a run that never reported an ending is dropped rather than working for ever", activity.snapshot() == [])

print("\n-- whose request counts as 'this PC' --------------------------")
check("loopback", activity.is_local_host("127.0.0.1") and activity.is_local_host("::1"))
check("IPv4 seen through IPv6", activity.is_local_host("::ffff:127.0.0.1"))
check("an address in the office is not", not activity.is_local_host("192.168.77.200"))
check("nothing is not", not activity.is_local_host(None) and not activity.is_local_host(""))
activity._own_cache.update(at=time.time(), addrs={"127.0.0.1", "::1", "192.168.1.20"})
check("the PC's own network address counts (a browser opened by address, not 'localhost')",
      activity.is_local_host("192.168.1.20"))
activity._own_cache.update(at=0.0, addrs=set())

print("\n-- the tracker never breaks a run -----------------------------")
real_label = activity.case_label
activity.case_label = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk on fire"))
check("start() swallows its own error and returns None", activity.start("u", "x", team_id="t", client_id="c", case_id="k") is None)
activity.case_label = real_label
check("snapshot() on a damaged registry returns an empty list, not an error",
      isinstance(activity.snapshot(), list))

print("\n-- the settings file ------------------------------------------")
p = pets_prefs._path()
if p.exists():
    p.unlink()
check("no file -> the defaults (on, medium, names shown)", pets_prefs.load() == {"enabled": True, "size": "medium", "hide_names": False})
check("a change is saved", pets_prefs.save({"enabled": False, "size": "large"}) == {"enabled": False, "size": "large", "hide_names": False})
check("and remembered", pets_prefs.load()["enabled"] is False)
pets_prefs.save({"size": "gigantic", "enabled": "yes", "hide_names": 1})
check("invalid values are ignored, the rest kept", pets_prefs.load() == {"enabled": False, "size": "large", "hide_names": False})
p.write_text("{ not json", encoding="utf-8")
check("a damaged file means the defaults, not an error", pets_prefs.load()["enabled"] is True)
p.write_text(json.dumps(["wrong", "shape"]), encoding="utf-8")
check("the wrong shape means the defaults", pets_prefs.load()["size"] == "medium")
p.unlink()

print("\n-- the overlay's feed: only the overlay, only from this PC -------")
activity.reset()
os.environ.pop(pets_mod.TOKEN_ENV, None)
H = lambda t: {pets_mod.TOKEN_HEADER: t}
real_is_local = fleet.is_local
with TestClient(app) as c:
    r = c.get("/api/pets/feed", headers=H("anything"))
    check("with no token configured the feed does not exist (404)", r.status_code == 404, str(r.status_code))
    os.environ[pets_mod.TOKEN_ENV] = "s3cret-token-value"
    check("no token -> 404", c.get("/api/pets/feed").status_code == 404)
    check("a wrong token -> 404", c.get("/api/pets/feed", headers=H("wrong")).status_code == 404)
    check("a near-miss token -> 404", c.get("/api/pets/feed", headers=H("s3cret-token-valu")).status_code == 404)
    fleet.is_local = lambda ip: False
    check("the right token from the office network -> 404", c.get("/api/pets/feed", headers=H("s3cret-token-value")).status_code == 404)
    fleet.is_local = real_is_local
    check("overlay not seen yet", pets_mod._overlay_running() is False)
    r = c.get("/api/pets/feed", headers=H("s3cret-token-value"))
    check("the right token from this PC -> 200", r.status_code == 200, r.text[:120])
    j = r.json()
    check("it reports the settings and the pets", j["enabled"] is True and j["size"] == "medium" and j["pets"] == [], str(j))
    check("and the overlay now counts as running", pets_mod._overlay_running() is True)

    activity.start("u1", "Extraction", local=True)
    activity.start("u2", "Chat reply", local=False)
    j = c.get("/api/pets/feed", headers=H("s3cret-token-value")).json()
    check("only this PC's runs are in the feed", len(j["pets"]) == 1 and j["pets"][0]["task"] == "Extraction", str(j))
    pets_prefs.save({"enabled": False})
    j = c.get("/api/pets/feed", headers=H("s3cret-token-value")).json()
    check("with pets switched off the feed says so and lists nothing", j["enabled"] is False and j["pets"] == [], str(j))
    pets_prefs.save({"enabled": True, "hide_names": True})
    j = c.get("/api/pets/feed", headers=H("s3cret-token-value")).json()
    check("with names hidden the feed carries no case name", j["pets"][0]["name"].startswith("Case "), str(j))
    pets_prefs.save({"hide_names": False})

    print("\n-- a pet click reaches the open page ---------------------------")
    TOK = H("s3cret-token-value")
    check("a click report needs the token", c.post("/api/pets/click", json={"page": "/x"}).status_code == 404)
    fleet.is_local = lambda ip: False
    check("…and must come from this PC", c.post("/api/pets/click", json={"page": "/x"}, headers=TOK).status_code == 404)
    fleet.is_local = real_is_local
    pets_mod._page_seen["at"] = 0.0
    r = c.post("/api/pets/click", json={"page": "/clients/c1/cases/k1/review"}, headers=TOK)
    check("with no page open the overlay is told so", r.status_code == 200 and r.json() == {"live": False}, r.text)
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Pets Firm"})
    real_local_req = activity.request_is_local
    activity.request_is_local = lambda req: True
    j = c.get("/api/pets/click?since=-1").json()
    check("a page's first look sets its baseline and returns no destination", j["page"] == "" and j["id"] >= 1, str(j))
    base = j["id"]
    check("now a page is counted as open", c.post("/api/pets/click", json={"page": "/a/b"}, headers=TOK).json() == {"live": True})
    j = c.get(f"/api/pets/click?since={base}").json()
    check("the next look is given the destination", j["page"] == "/a/b" and j["id"] == base + 1, str(j))
    j = c.get(f"/api/pets/click?since={j['id']}").json()
    check("and only once", j["page"] == "", str(j))
    c.post("/api/pets/click", json={"page": "//evil.example/x"}, headers=TOK)
    j = c.get(f"/api/pets/click?since={base + 1}").json()
    check("an address that leaves the app becomes the home page", j["page"] == "/", str(j))
    pets_mod._click["at"] = time.time() - 120
    c.post("/api/pets/click", json={"page": "/old"}, headers=TOK)
    pets_mod._click["at"] = time.time() - 120
    check("a click nobody picked up for a while is not replayed", c.get(f"/api/pets/click?since={base + 2}").json()["page"] == "")
    activity.request_is_local = lambda req: False
    check("a page on another PC never navigates", c.get(f"/api/pets/click?since={base}").json()["page"] == "")
    activity.request_is_local = real_local_req
    c.post("/api/auth/logout")

    print("\n-- the settings page's door -------------------------------------")
    check("signed out: refused", c.get("/api/pets/state").status_code == 401)
    c.post("/api/auth/login", json={"username": "owner", "password": "owner-password-1"})
    me = c.get("/api/auth/me").json()
    team = me.get("team_id")
    activity.reset()
    activity.start(me["user_id"], "Review", local=True)

    real_local = activity.is_local_host
    activity.is_local_host = lambda h: False
    s = c.get("/api/pets/state").json()
    check("from another PC: settings readable, no pets listed, flagged as not this PC",
          s["this_pc"] is False and s["pets"] == [] and s["prefs"]["enabled"] is True, str(s))
    r = c.put("/api/pets/prefs", json={"enabled": False})
    check("from another PC: changing the settings is refused (403)", r.status_code == 403, str(r.status_code))
    check("and nothing changed", pets_prefs.load()["enabled"] is True)

    activity.is_local_host = lambda h: True
    s = c.get("/api/pets/state").json()
    check("from this PC: the pets are listed", s["this_pc"] is True and len(s["pets"]) == 1, str(s))
    check("it says whether the overlay is supported and running",
          s["overlay_supported"] in (True, False) and s["overlay_running"] in (True, False))
    r = c.put("/api/pets/prefs", json={"enabled": False, "size": "small"})
    check("from this PC: settings change", r.status_code == 200 and r.json()["prefs"]["enabled"] is False and r.json()["prefs"]["size"] == "small", r.text[:120])
    check("an invalid size is a 400", c.put("/api/pets/prefs", json={"size": "huge"}).status_code == 400)
    c.put("/api/pets/prefs", json={"enabled": True, "size": "medium"})

    print("\n-- a real chat run through the real endpoint --------------------")
    import app.routers.chat as chat_mod
    from app.services import model_router as mr
    from app.storage.chat_store import ChatRepo
    from app.storage.repositories import CaseRepo, ClientRepo
    from app.models.domain import CaseCreate, ClientCreate
    chat_mod._known_model = lambda mid: True
    chat_mod._case_context = lambda case_id, team_id, purpose="soa": ("RES", "CCM")

    client = ClientRepo(team).create(ClientCreate(advisor_id="adv", display_name="Patel"))
    case = CaseRepo(team).create(CaseCreate(client_id=client.client_id, year="2026", name="Retirement review"))
    chat_id = c.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    ChatRepo(team).update(chat_id, {"case_id": case.case_id})

    during = []

    def slow_ok(**kw):
        for i in range(3):
            during.append(activity.snapshot())
            yield {"type": "delta", "text": f"part {i} "}
            time.sleep(0.05)
        yield {"type": "done", "text": "all good", "tokens_in": 1, "tokens_out": 1,
               "reasoning_tokens": 0, "cached_tokens": 0, "finish_reason": "stop"}
    activity.reset()
    mr.router.stream = slow_ok
    with c.stream("POST", f"/api/chat/sessions/{chat_id}/send", json={"message": "hi"}) as st:
        "".join(st.iter_text())
    mid = during[1] if len(during) > 1 else []
    check("while it runs there is one working pet", len(mid) == 1 and mid[0]["state"] == "working", str(mid))
    check("it carries the client and case NAME, not an id", mid and mid[0]["name"] == "Patel — Retirement review", str(mid))
    check("it says what is running and where a click should go",
          mid and mid[0]["task"] == "Chat reply" and mid[0]["page"] == f"/clients/{client.client_id}/cases/{case.case_id}", str(mid))
    end = activity.snapshot()
    check("when the reply finishes the pet says done", len(end) == 1 and end[0]["state"] == "done", str(end))

    def boom(**kw):
        yield {"type": "delta", "text": "x"}
        yield {"type": "error", "error": "provider fell over"}
    activity.reset()
    mr.router.stream = boom
    with c.stream("POST", f"/api/chat/sessions/{chat_id}/send", json={"message": "again"}) as st:
        "".join(st.iter_text())
    check("a provider error ends the pet as failed", [s["state"] for s in activity.snapshot()] == ["failed"], str(activity.snapshot()))

    def long(**kw):
        for i in range(80):
            yield {"type": "delta", "text": f"p{i} "}
            time.sleep(0.05)
        yield {"type": "done", "text": "never", "tokens_in": 1, "tokens_out": 1, "reasoning_tokens": 0,
               "cached_tokens": 0, "finish_reason": "stop"}
    import threading
    activity.reset()
    mr.router.stream = long
    threading.Timer(0.5, lambda: c.post("/api/chat/runs/pet-run-1/cancel")).start()
    with c.stream("POST", f"/api/chat/sessions/{chat_id}/send", json={"message": "stop me", "run_id": "pet-run-1"}) as st:
        "".join(st.iter_text())
    check("pressing Stop ends the pet as stopped", [s["state"] for s in activity.snapshot()] == ["stopped"], str(activity.snapshot()))

    # a general chat (no case) works too, and nothing about the pet can fail it
    gen_chat = c.post("/api/chat/sessions", json={"model_id": "openrouter:x/y"}).json()["chat_id"]
    activity.reset()
    mr.router.stream = slow_ok
    real_sweep = activity._sweep_locked
    activity._sweep_locked = lambda now: (_ for _ in ()).throw(RuntimeError("pets are broken"))
    try:
        with c.stream("POST", f"/api/chat/sessions/{gen_chat}/send", json={"message": "hi"}) as st:
            body = "".join(st.iter_text())
        check("even if the tracker's own bookkeeping raised, the reply still arrives", "all good" in body or "part 0" in body, body[-200:])
    except Exception as exc:                                    # noqa: BLE001
        check("even if the tracker's own bookkeeping raised, the reply still arrives", False, repr(exc))
    activity._sweep_locked = real_sweep
    activity.is_local_host = real_local

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
