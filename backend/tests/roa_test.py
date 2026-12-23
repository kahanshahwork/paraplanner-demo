"""
Record of advice in the paraplanning workbench: what it stands on, and what the writer is sent.

Run:  python tests/roa_test.py

What is checked:
  1. A record of advice chat needs a case, and cannot be sent until the case holds an
     earlier advice document and the record of what the adviser confirmed.
  2. A confirmation is dated and says how; "not yet confirmed" is carried as a question.
  3. The writer receives, in this order: its kit, then the client picture, the earlier
     advice and the record, then the instruction.
  4. With no model of its own assigned, drafting uses the SoA's.
"""
import json
import os
import tempfile

_TMP_ROOT = tempfile.mkdtemp(prefix="pproa-")
os.environ["PP_DATA_ROOT"] = _TMP_ROOT
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")

import _paths  # noqa: F401,E402
import app.core.settings as _boot                  # noqa: E402
import test_activation_support                # noqa: E402
test_activation_support.license_this_install("RoA Firm")
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL", "PP_RUN_MODE"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP_ROOT:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient           # noqa: E402
from app.main import app                             # noqa: E402
from app.routers import chat as chat_router_mod      # noqa: E402
from app.services import task_models                  # noqa: E402
from app.services import run_gateway                # noqa: E402

PASS, FAIL = [], []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    print(("  ok   " if condition else "  FAIL ") + name + (f"  - {detail}" if detail and not condition else ""))


def run(client):
    r = client.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                              "display_name": "Owner", "firm_name": "RoA Firm"})
    check("owner created", r.status_code == 200, r.text)
    client.post("/api/auth/teams", json={"name": "Team One"})
    adv = client.post("/api/advisors", json={"name": "A. Adviser"}).json()
    cl = client.post("/api/clients", json={"display_name": "Test Client", "advisor_id": adv.get("advisor_id")}).json()
    case_id = client.post(f"/api/clients/{cl['client_id']}/cases",
                          json={"client_id": cl["client_id"], "year": "2026", "name": "Case One"}).json()["case_id"]
    base = f"/api/roa/cases/{case_id}"
    from app.storage.repositories import ClientRepo
    team_id = next(p.name for p in _boot.DATA_ROOT.rglob("teams/*") if ClientRepo(p.name).list())

    print("\n-- the earlier advice -------------------------------------------")
    r = client.get(base)
    check("a new case holds nothing", r.status_code == 200 and r.json() == {"documents": [], "check": None}, r.text[:200])
    check("an unknown case is refused", client.get("/api/roa/cases/nope").status_code == 404)

    def add(name, body, kind="soa", dated="2025-03-01"):
        return client.post(base + "/documents", files={"document": (name, body)}, data={"kind": kind, "dated": dated})

    check("a spreadsheet is not advice", add("a.xlsx", b"x").status_code == 400)
    check("an unknown kind is refused", add("a.txt", b"words", kind="memo").status_code == 400)
    check("a future date is refused", add("a.txt", b"words", dated="2999-01-01").status_code == 400)
    check("an empty document is refused", add("a.txt", b"  ").status_code == 400)
    r = add("earlier.txt", b"EARLIER-ADVICE-BODY")
    check("an earlier SoA is kept", r.status_code == 200 and len(r.json()["documents"]) == 1, r.text[:200])

    print("\n-- the check with the client ------------------------------------")
    def put(**k):
        body = {"status": "unchanged", "checked_on": "2026-01-05", "how": "by email", "changes": ""}
        body.update(k)
        return client.put(base + "/check", json=body)

    check("'nothing changed' with changes listed is refused", put(changes="x").status_code == 400)
    check("changes must be described", put(status="changed").status_code == 400)
    check("how it was confirmed is required", put(how=" ").status_code == 400)
    check("an unknown answer is refused", put(status="maybe").status_code == 400)

    print("\n-- the chat ------------------------------------------------------")
    check("a record of advice chat needs a case",
          client.post("/api/chat/sessions", json={"mode": "roa"}).status_code == 400)
    s = client.post("/api/chat/sessions", json={"mode": "roa", "case_id": case_id})
    check("a record of advice chat is made", s.status_code == 200 and s.json().get("mode") == "roa", s.text[:200])
    chat = s.json()

    from app.storage.repositories import CCMRepo
    CCMRepo.get_current = lambda self, c, k: {"_version": 1, "marker": "PICTURE-NOW"}
    run_gateway._PURPOSES["roa"] = ("roa", lambda: "ROA-KIT-TEXT")
    run_gateway._PURPOSES["soa"] = ("soa", lambda: "SOA-KIT-TEXT")

    def build():
        return chat_router_mod._build_messages(chat, "Draft it.", team_id=team_id)

    try:
        build()
        ok = False
    except Exception as exc:                                    # noqa: BLE001
        ok = getattr(exc, "status_code", None) == 409 and "confirmed" in str(exc.detail).lower()
    check("no drafting before the check is recorded", ok)
    check("the check is recorded", put().status_code == 200)

    msgs = build()
    soa_chat = dict(chat, mode=None)
    plain = chat_router_mod._build_messages(soa_chat, "Draft it.", team_id=team_id)
    check("an SoA chat on the same case gets the SoA kit and none of the earlier advice",
          plain[0]["content"] == "SOA-KIT-TEXT" and "EARLIER-ADVICE-BODY" not in plain[-1]["content"])
    user = msgs[-1]["content"]
    check("the kit is the system message", msgs[0] == {"role": "system", "content": "ROA-KIT-TEXT"})
    order = [user.find(x) for x in ("PICTURE-NOW", "EARLIER-ADVICE-BODY", "nothing significant has changed",
                                    "=== INSTRUCTION ===", "Draft it.")]
    check("picture, earlier advice, record, instruction, in that order",
          all(i >= 0 for i in order) and order == sorted(order), str(order))
    check("the same inputs give the same prompt", build() == msgs)
    check("the adviser may not have confirmed yet",
          put(status="not_confirmed", checked_on="", how="").status_code == 200)
    check("and then the writer is told so",
          "NOT yet confirmed" in build()[-1]["content"])
    check("a chat can be switched to an SoA and back",
          client.patch(f"/api/chat/sessions/{chat['chat_id']}", json={"mode": "soa"}).json().get("mode") == "soa")

    doc_id = client.get(base).json()["documents"][0]["doc_id"]
    check("a document can be removed", client.delete(f"{base}/documents/{doc_id}").status_code == 200)
    try:
        build()
        ok = False
    except Exception as exc:                                    # noqa: BLE001
        ok = getattr(exc, "status_code", None) == 409
    check("no drafting without earlier advice", ok)

    typed = {"dated": "2024-03-01", "given_by": "A. Adviser, Licensee", "circumstances": "CIRC-TYPED",
             "recommended": "REC-TYPED", "why": "WHY-TYPED", "source": "File note", "own_soa": True}
    check("typed particulars need our own earlier SoA",
          client.post(f"{base}/entered", json={**typed, "own_soa": False}).status_code == 400)
    check("and every box", client.post(f"{base}/entered", json={**typed, "why": " "}).status_code == 400)
    check("earlier advice can be typed in", client.post(f"{base}/entered", json=typed).status_code == 200)
    user = build()[-1]["content"]
    check("the writer is given it, marked as typed and not the document",
          all(x in user for x in ("TYPED IN BY HAND", "CIRC-TYPED", "REC-TYPED", "WHY-TYPED", "File note")))

    print("\n-- the model -------------------------------------------------")
    task_models._settings.set_many({task_models.SETTING_KEY: json.dumps({"soa": {"model": "openrouter:a/soa"}})})
    check("with none of its own, the SoA's model drafts", task_models.model_for(task_models.ROA) == "openrouter:a/soa")
    task_models._settings.set_many({task_models.SETTING_KEY: json.dumps(
        {"soa": {"model": "openrouter:a/soa"}, "roa": {"model": "openrouter:a/roa"}})})
    check("its own assignment wins", task_models.model_for(task_models.ROA) == "openrouter:a/roa")


def main():
    with TestClient(app) as client:
        run(client)
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
