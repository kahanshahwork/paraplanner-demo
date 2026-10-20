#!/usr/bin/env python3
"""The Worker and the update service, tested against EACH OTHER over real HTTP.

    python update_e2e_test.py

The REAL kit-service/worker.js runs on a local port (kit-service/update_e2e_server.mjs,
backed by a real SQLite). The supplier's side is played by the real packer and the
real order signer; the PC's side is the real Updater using the real HTTP client
(winops.make_http), with only the Windows layer faked.

WHY IT EXISTS. updater_core_test.py proves the update service's decisions against an
imitation Worker, and update_test.mjs proves the Worker against an imitation client.
Two imitations can agree with each other and both be wrong about the real thing - a
field named differently, a signature that did not survive a round trip through JSON.
This is the one test where the two real halves meet.

WHAT IT CANNOT PROVE: Windows (stopping/starting processes, Task Scheduler, the Inno
uninstaller) and the real Cloudflare network. See SETUP.md.
"""
import base64
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "updater"))
import ed25519 as ed          # noqa: E402
import releasefmt as rf       # noqa: E402
import releasetool as rt      # noqa: E402
import updater_core as core   # noqa: E402
import winops                 # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


SERVER = HERE.parent / "kit-service" / "update_e2e_server.mjs"
if not SERVER.is_file():
    print("SKIPPED: kit-service/update_e2e_server.mjs not found beside installer/")
    sys.exit(0)
try:
    node = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=20)
    have_node = node.returncode == 0
except Exception:                                              # noqa: BLE001
    have_node = False
if not have_node:
    print("SKIPPED: Node is not installed, so the real Worker cannot be run. (Preflight on your PC runs it.)")
    sys.exit(0)

tmp = None
proc = subprocess.Popen(["node", str(SERVER)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
try:
    line = ""
    t0 = time.time()
    while time.time() - t0 < 30:
        line = proc.stdout.readline()
        if line.startswith("PORT "):
            break
    if not line.startswith("PORT "):
        print("SKIPPED: the Worker test server did not start (does this Node have node:sqlite?)")
        proc.kill()
        sys.exit(0)
    BASE = f"http://127.0.0.1:{line.split()[1].strip()}"

    ADMIN = "e2e-admin-secret"
    ACTIVE, REVOKED = "pp1.e2e.active", "pp1.e2e.revoked"

    def admin(method, path, body=None, raw=None, secret=ADMIN):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"X-Admin-Secret": secret, "Content-Type": "application/json",
                                              "X-Actor": "e2e"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")

    def app_post(token, path, body):
        req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")

    SEED, PUB = ed.generate()
    CH = "demo"

    # ---- two PCs: one on a good licence, one on a withdrawn one -----------------------
    app_post(ACTIVE, "/v1/hello", {"install_id": "ins_acme01", "firm": "Acme Paraplanning Ltd", "app_version": "0.7.14",
                                   "fingerprint": "mac_acme", "hostname": "RECEPTION", "os": "Windows 11"})
    code, _ = admin("POST", "/admin/orders", {"order_b64": "x", "sig": "y"})
    check("the Worker is up and guarded", code == 400)

    def sha(b):
        return hashlib.sha256(b).hexdigest()

    def write_bundle(root, version, seq, files):
        for rel, content in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content.encode())
        man = {"format": 1, "app_version": version, "ui_build": f"{version}+{seq}", "build_seq": seq,
               "requirements_sha256": "r1", "channel": CH, "files": {r: sha((root / r).read_bytes()) for r in files}}
        (root / "install_manifest.json").write_text(json.dumps(man))

    CHJ = json.dumps({"channel": CH, "port": 8001, "data_dir": "ParaIQ-Demo", "app_name": "ParaIQ DEMO"})
    OLD = {"backend/app/main.py": "old", "backend/channel.json": CHJ, "launcher.pyw": "# l"}
    NEW = {"backend/app/main.py": "NEW", "backend/app/extra.py": "more", "backend/channel.json": CHJ, "launcher.pyw": "# l"}

    class Ops:
        def __init__(self, app):
            self.app, self.running, self.calls, self.idle = app, True, [], True

        def sleep(self, s): pass

        def _v(self):
            try:
                return json.loads((self.app / "install_manifest.json").read_text())["app_version"]
            except Exception:                                  # noqa: BLE001
                return None

        def app_health(self, port): return {"status": "ok", "version": self._v()} if self.running else None
        def app_idle(self, port): return self.idle if self.running else None
        def smoke(self, staged, app): return True, "ok"
        def stop_app(self, app): self.calls.append("stop"); self.running = False
        def start_app(self, app): self.calls.append("start"); self.running = True; return True
        def spawn_uninstall(self, app, work): self.calls.append("uninstall"); return True
        def spawn_delayed_rmdir(self, path): self.calls.append("rmdir")

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="paraiq-e2e-"))

    def make_pc(name, token, install_id):
        root = tmp / name
        app, data, work = root / "Program Files" / "ParaIQ-Demo", root / "ProgramData" / "data", root / "ProgramData" / "Updater"
        write_bundle(app, "0.7.14", 100, OLD)
        (app / "python").mkdir(parents=True)
        (app / "python" / "python.exe").write_bytes(b"INTERPRETER")
        (data / "cases").mkdir(parents=True)
        (data / "cases" / "client.json").write_text("THE FIRM'S CLIENT")
        ops = Ops(app)
        up = core.Updater(app_dir=app, work_dir=work, data_root=data, public_key=PUB, channel=CH, install_id=install_id,
                          port=8001, http=winops.make_http(BASE, token), ops=ops, log=lambda m: None)
        return app, data, ops, up

    acme_app, acme_data, acme_ops, acme = make_pc("acme", ACTIVE, "ins_acme01")

    print("\n-- nothing to do ------------------------------------------------------------")
    r = acme.run_once()
    check("with no order the PC just reports in", r["outcome"] == "none", str(r))
    code, ov = admin("GET", "/admin/updates")
    row = [x for x in ov["rows"] if x["install_id"] == "ins_acme01"]
    check("the Worker now knows its version, build and that the app is running",
          row and row[0]["version"] == "0.7.14" and row[0]["build_seq"] == 100 and row[0]["app_running"] == 1, str(ov)[:300])

    print("\n-- the supplier publishes a release and orders an update --------------------")
    stage = tmp / "stage"
    (stage / "python").mkdir(parents=True)
    (stage / "python" / "python.exe").write_bytes(b"MUST NOT SHIP")
    write_bundle(stage, "0.7.15", 200, NEW)
    rel = rt.make_release(stage, tmp / "release", SEED, channel=CH, version="0.7.15", build_seq=200, requirements_sha256="r1")
    zbytes = rel["zip"].read_bytes()
    code, out = admin("POST", "/admin/releases", {"release_json_b64": base64.b64encode(rel["release_json"].read_bytes()).decode(),
                                                  "sig": rel["sig"].read_text().strip()})
    check("the Worker accepts the signed description the packer made", code == 200, str(out))
    code, out = admin("PUT", "/admin/release-package?version=0.7.15", raw=zbytes)
    check("…and the package", code == 200 and out["bytes"] == len(zbytes), str(out))
    o = rf.make_order(SEED, action="update", install_id="ins_acme01", channel=CH, version="0.7.15")
    code, out = admin("POST", "/admin/orders", {"order_b64": o["order_b64"], "sig": o["sig"]})
    check("…and the signed order the signer made", code == 200, str(out))

    print("\n-- the PC picks it up ----------------------------------------------------------")
    acme_ops.idle = False
    r = acme.run_once()
    check("a PC in the middle of work waits, and says so", r["outcome"] == "deferred", str(r))
    acme_ops.idle = True
    r = acme.run_once()
    check("when it is quiet the update is applied", r["outcome"] == "ok", str(r))
    check("the new files are in place and the old-only ones are not",
          (acme_app / "backend/app/main.py").read_text() == "NEW" and (acme_app / "backend/app/extra.py").exists())
    check("the interpreter was not touched", (acme_app / "python" / "python.exe").read_bytes() == b"INTERPRETER")
    check("the firm's data was not touched", (acme_data / "cases" / "client.json").read_text() == "THE FIRM'S CLIENT")
    check("the app was stopped and started again", acme_ops.calls == ["stop", "start"], str(acme_ops.calls))
    code, ov = admin("GET", "/admin/updates")
    reports = [x["outcome"] for x in ov["reports"] if x["install_id"] == "ins_acme01"]
    check("the Worker was told: deferred, then ok", "deferred" in reports and "ok" in reports, str(reports))
    row = [x for x in ov["rows"] if x["install_id"] == "ins_acme01"][0]
    check("and the order is finished for that PC", row["pending"] == 0, str(row))
    r = acme.run_once()
    check("the next check finds nothing", r["outcome"] == "none", str(r))

    print("\n-- a repair ------------------------------------------------------------------------")
    (acme_app / "backend/app/main.py").write_text("DAMAGED")
    o = rf.make_order(SEED, action="repair", install_id="ins_acme01", channel=CH, version="0.7.15")
    admin("POST", "/admin/orders", {"order_b64": o["order_b64"], "sig": o["sig"]})
    r = acme.run_once()
    check("a repair re-lays every file", r["outcome"] == "ok" and (acme_app / "backend/app/main.py").read_text() == "NEW", str(r))

    print("\n-- a forged order cannot reach into a PC ----------------------------------------------")
    forged = rf.make_order(ed.generate()[0], action="remove", install_id="ins_acme01", channel=CH)
    code, out = admin("POST", "/admin/orders", {"order_b64": forged["order_b64"], "sig": forged["sig"]})
    check("the Worker relays it (it cannot tell - it has no key)", code == 200, str(out))
    r = acme.run_once()
    check("the PC refuses it: not signed by the supplier", r["outcome"] == "none", str(r))
    check("…and the program is still there", (acme_app / "install_manifest.json").is_file() and "uninstall" not in acme_ops.calls)

    print("\n-- the kill switch, on a PC whose licence was withdrawn ---------------------------------")
    # register the install on the Worker the way the app does, then withdraw the licence
    app_post("pp1.e2e.active", "/v1/hello", {"install_id": "ins_cut0001", "firm": "Cut Off Ltd", "app_version": "0.7.14",
                                             "fingerprint": "mac_cut", "hostname": "OFFICE-2", "os": "Windows 11"})
    cut_app, cut_data, cut_ops, cut = make_pc("cut", REVOKED, "ins_cut0001")
    code, ov0 = admin("GET", "/admin/updates")
    o = rf.make_order(SEED, action="remove", install_id="ins_cut0001", channel=CH, note="licence ended")
    code, out = admin("POST", "/admin/orders", {"order_b64": o["order_b64"], "sig": o["sig"]})
    check("a removal order for that PC is accepted", code == 200, str(out))
    upd = rf.make_order(SEED, action="update", install_id="ins_cut0001", channel=CH, version="0.7.15")
    admin("POST", "/admin/orders", {"order_b64": upd["order_b64"], "sig": upd["sig"]})
    r = cut.run_once()
    check("the withdrawn-licence PC receives the removal", r["outcome"] == "removed", str(r))
    check("…and was NOT updated on the way (a withdrawn licence gets removals only)",
          (cut_app / "backend/app/main.py").read_text() == "old" and "start" not in cut_ops.calls, str(cut_ops.calls))
    check("the program was stopped and the uninstaller started", cut_ops.calls[:2] == ["stop", "uninstall"], str(cut_ops.calls))
    check("THE FIRM'S DATA IS STILL THERE", (cut_data / "cases" / "client.json").read_text() == "THE FIRM'S CLIENT")
    check("…with a note telling them so", any(cut_data.glob("*.txt")))
    code, ov = admin("GET", "/admin/updates")
    check("the Worker was told it is being removed", any(x["install_id"] == "ins_cut0001" and x["outcome"] == "removing" for x in ov["reports"]), str(ov["reports"])[:300])

    print("\n-- a lost licence key reaches nothing else -------------------------------------------------")
    code, out = app_post(REVOKED, "/v1/update/package", {"install_id": "ins_cut0001", "version": "0.7.15"})
    check("a withdrawn licence is never sent a package", code == 403)
    code, out = app_post("pp1.not.a.licence", "/v1/update/check", {"install_id": "ins_x"})
    check("an unknown key gets nothing", code == 403)
finally:
    proc.kill()
    if tmp is not None:
        shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
