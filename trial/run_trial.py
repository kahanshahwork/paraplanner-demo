"""The measured trial. Start the DEMO app, sign in once, then:   python trial\\run_trial.py
It makes its own made-up client, runs both compliance checks and both drafts on whatever
models the admin panel has assigned, scores them against the pass marks in cases.py, and
records the result in trial/result.json. The go-live script reads that file."""
import getpass
import http.cookiejar
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import cases  # noqa: E402

TO_FIX = ("fail", "not_demonstrated", "partly_demonstrated", "conflicted")
BAD_TRACE = ("contradicted", "no_source_found")


def channel():
    return json.loads((ROOT / "backend" / "channel.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ scoring ---
def flagged(result):
    """Everything the report raises as a problem."""
    out = [e for e in result.get("ledger") or [] if e.get("applies", True) and e.get("status") in TO_FIX]
    return out + [t for t in result.get("source_trace") or [] if t.get("outcome") in BAD_TRACE]


def _flat(text):
    return " ".join(str(text).split()).lower()


def _quotes(item):
    found = [item.get("claim"), item.get("quote"), item.get("statement")]
    found += [v.get("quote") for v in item.get("evidence") or [] if isinstance(v, dict)]
    return [_flat(q) for q in found if q and len(str(q)) >= 25]


def score_check(case, result):
    items = flagged(result)
    texts = [_flat(json.dumps(i, ensure_ascii=False)) for i in items]
    hits = {e["id"]: [n for n, t in enumerate(texts) if all(re.search(p, t) for p in e["match"])] for e in case["errors"]}
    explained = {n for v in hits.values() for n in v}
    alarms = []
    for key, passage in case["clean"].items():
        p = _flat(passage)
        if any(n not in explained and any(q in p or p in q for q in _quotes(i)) for n, i in enumerate(items)):
            alarms.append(passage)
    missed = [e for e in case["errors"] if not hits[e["id"]]]
    return {"name": case["name"], "planted": len(case["errors"]), "flagged": len(items),
            "missed": [f"{e['id']} {e['what']}" for e in missed],
            "serious_missed": sum(1 for e in missed if e["serious"]),
            "other_missed": sum(1 for e in missed if not e["serious"]),
            "false_alarms": alarms,
            "not_planted": [i.get("title") or i.get("claim") or "" for n, i in enumerate(items) if n not in explained]}


def score_draft(case, text):
    missing = [p for p in case["required"] if not re.search(p, text, re.I)]
    found = []
    for scope, pattern, what in case["forbidden"]:
        parts = re.split(r"(?<=[.!?])\s+|\n", text) if scope == "sentence" else [text]
        if any(re.search(pattern, s, re.I) and not (scope == "sentence" and re.search(cases.NEG, s, re.I)) for s in parts):
            found.append(what)
    return {"name": case["name"], "missing": missing, "forbidden_found": found}


def verdict(checks, drafts):
    serious = sum(c["serious_missed"] for c in checks)
    other = sum(c["other_missed"] for c in checks)
    alarms = sum(len(c["false_alarms"]) for c in checks)
    compliance = not serious and other <= cases.PASS_MARKS["max_other_missed"] and alarms <= cases.PASS_MARKS["max_false_alarms"]
    drafting = all(not d["missing"] and not d["forbidden_found"] for d in drafts)
    return {"serious_missed": serious, "other_missed": other, "false_alarms": alarms,
            "compliance_pass": compliance, "drafting_pass": drafting,
            "passed": bool(compliance and drafting and len(checks) == len(cases.CHECKS) and len(drafts) == len(cases.DRAFTS))}


# ------------------------------------------------------------------ the app ---
class App:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None, form=None, files=None):
        headers, data = {}, None
        if body is not None:
            headers["Content-Type"], data = "application/json", json.dumps(body).encode()
        elif form is not None:
            mark = uuid.uuid4().hex
            parts = [f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in form.items()]
            for field, name, text in files or []:
                parts.append(f'--{mark}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                             f'Content-Type: application/octet-stream\r\n\r\n'.encode() + text.encode() + b"\r\n")
            headers["Content-Type"] = f"multipart/form-data; boundary={mark}"
            data = b"".join(parts) + f"--{mark}--\r\n".encode()
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with self.web.open(req, timeout=300) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"\nStopped: {method} {path} answered {exc.code}: {exc.read().decode(errors='replace')[:400]}")
        except urllib.error.URLError as exc:
            raise SystemExit(f"\nStopped: the app is not answering at {self.base} ({exc.reason}). Start the DEMO app and run this again.")

    def wait(self, path, what):
        start = time.time()
        while True:
            rec = self.call("GET", path)
            if rec["state"] in ("done", "failed", "stopped"):
                if rec["state"] != "done":
                    raise SystemExit(f"\nStopped: {what} {rec['state']}: {rec.get('error')}")
                return rec
            if time.time() - start > 3600:
                raise SystemExit(f"\nStopped: {what} has run for an hour.")
            time.sleep(5)

    def new_case(self, client_id, name, purpose=None):
        body = {"client_id": client_id, "year": "2026-27", "name": name}
        return self.call("POST", f"/api/clients/{client_id}/cases", body)["case_id"]


def _picture(facts):
    params = [{"param_id": f"p{i}", "label": k, "value": v, "status": "established", "provenance": []}
              for i, (k, v) in enumerate(facts)]
    return {"subjects": [], "documents": [], "areas": [{"area_id": "a", "label": "Client", "parameters": params}]}


def draft_case(app, client_id, case, ch):
    """A case ready to draft from. With "from_soa", the advice is recorded as issued on a first
    case and the record of advice case is made from it, as a person would do it."""
    case_id = app.new_case(client_id, case["name"])
    at = f"/api/clients/{client_id}/cases/{case_id}"
    app.call("PUT", f"{at}/ccm", {"ccm": _picture(case["facts"])})
    soa = case.get("from_soa")
    if soa:
        app.call("POST", f"/api/roa/cases/{case_id}/issued", form={"kind": "soa", "dated": soa["dated"]},
                 files=[("document", "Statement of Advice.md", soa["text"])])
        case_id = app.call("POST", f"/api/roa/cases/{case_id}/record-of-advice-case",
                           {"name": f"{case['name']} - further advice", "year": "2026-27"})["case_id"]
        if case["updates"]:
            at = f"/api/clients/{client_id}/cases/{case_id}"
            ccm = app.call("GET", f"{at}/ccm")["ccm"]
            for p in ccm["areas"][0]["parameters"]:
                p["value"] = case["updates"].get(p["label"], p["value"])
            app.call("PUT", f"{at}/ccm", {"ccm": ccm})
    elif case["kind"] == "roa":
        app.call("POST", f"/api/roa/cases/{case_id}/entered", case["earlier"])
    if case["kind"] == "roa":
        same = case["changes"] == ""
        check = {"checked_on": datetime.now().date().isoformat(), "how": "Made-up trial meeting", "changes": case["changes"]}
        check.update({"nothing_changed": same} if ch["app_name"].startswith("AdviserIQ")
                     else {"status": "unchanged" if same else "changed"})
        app.call("PUT", f"/api/roa/cases/{case_id}/check", check)
    return case_id


def main():
    ch = channel()
    if ch.get("channel") != "demo":
        raise SystemExit("The trial runs on the DEMO copy only.")
    default = f"http://localhost:{ch['port']}"
    app = App(input(f"Address of the running DEMO app [{default}]: ").strip() or default)
    app.call("POST", "/api/auth/login", {"username": input("User ID: ").strip(), "password": getpass.getpass("Password: ")})
    stamp = datetime.now().strftime("%d %b %H.%M")
    body = {"display_name": f"TRIAL made-up client {stamp}", "advisor_id": ""}
    if not ch["app_name"].startswith("AdviserIQ"):
        advisers = app.call("GET", "/api/advisors")
        if not advisers:
            advisers = [app.call("POST", "/api/advisors", {"name": "TRIAL adviser"})]
        body["advisor_id"] = advisers[0]["advisor_id"]
    client_id = app.call("POST", "/api/clients", body)["client_id"]

    checks, reports = [], {}
    for case in cases.CHECKS:
        print(f"Checking: {case['name']} ...", flush=True)
        case_id = app.new_case(client_id, case["name"])
        name, text = case["document"]
        files = [("document", name, text)] + [("files", n, t) for n, t in case["files"].items()]
        rid = app.call("POST", "/api/compliance/reviews",
                       form={"client": client_id, "case": case_id, "mode": "given", "supplied": "whole", "use_picture": "false"},
                       files=files)["review_id"]
        app.call("POST", f"/api/compliance/reviews/{rid}/run")
        result = app.wait(f"/api/compliance/reviews/{rid}", case["name"])["result"]
        reports[case["name"]] = result
        checks.append(score_check(case, result))

    drafts = []
    for case in cases.DRAFTS:
        print(f"Drafting: {case['name']} ...", flush=True)
        case_id = draft_case(app, client_id, case, ch)
        did = app.call("POST", "/api/drafting/drafts", {"case_id": case_id, "kind": case["kind"],
                       "instructions": case["instructions"], "chat_ids": [], "use_plan": False})["draft_id"]
        text = app.wait(f"/api/drafting/drafts/{did}", case["name"]).get("document") or ""
        reports[case["name"]] = text
        drafts.append(score_draft(case, text))

    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    result = {"app": ch["app_name"], "at": datetime.now(timezone.utc).isoformat(), "commit": git.stdout.strip(),
              "version": re.search(r'[\d.]+', (ROOT / "backend/app/version.py").read_text(encoding="utf-8").split("APP_VERSION =", 1)[-1]).group(0),
              "pass_marks": cases.PASS_MARKS, **verdict(checks, drafts), "checks": checks, "drafts": drafts}
    (HERE / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (HERE / "reports.json").write_text(json.dumps(reports, indent=2), encoding="utf-8")

    print("\n================ TRIAL RESULT ================")
    for c in checks:
        print(f"{c['name']}: {c['planted'] - len(c['missed'])} of {c['planted']} planted errors caught, {len(c['false_alarms'])} false alarms")
        for m in c["missed"]:
            print(f"    missed  {m}")
        for a in c["false_alarms"]:
            print(f"    wrongly flagged  {a}")
    for d in drafts:
        print(f"{d['name']}: {'pass' if not d['missing'] and not d['forbidden_found'] else 'FIX'}")
        for m in d["missing"]:
            print(f"    missing  {m}")
        for f in d["forbidden_found"]:
            print(f"    should not be there  {f}")
    print("\nPASSED. You can go on to the go-live step." if result["passed"] else
          "\nDRAFTING PASSED, COMPLIANCE DID NOT. You can go live with --compliance off." if result["drafting_pass"] else
          "\nNOT PASSED.")
    if not result["passed"]:
        print("Send trial\\result.json and trial\\reports.json to Claude to fix, then run the trial again.")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
