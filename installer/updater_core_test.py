#!/usr/bin/env python3
"""The updater, end to end, on a pretend PC.

    python updater_core_test.py

A throwaway "installed" program folder, a data folder beside it, a fake control
plane that hands out signed orders and releases, and a fake Windows layer (stop,
start, health, trial run, uninstaller). The REAL packer builds the release and the
REAL updater runs against it.

WHAT THIS PROVES, AND WHAT IT CANNOT. It proves the decisions: what is accepted,
what is refused, that a failed update leaves the old program running, that the
firm's data is never touched. It cannot prove that Windows will stop a process,
start the app in someone's session, run the Inno uninstaller or let Task Scheduler
run SYSTEM tasks. Those are the first things to check on a real PC.

TO PROVE IT CATCHES THE BUG: let _unpack skip the hash check, let _swap skip the
rollback, or delete the data-folder test in assert_removable; this fails.
"""
import hashlib
import json
import os
import pathlib
import shutil
import sys
import tempfile
import zipfile
import io

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "updater"))
import ed25519 as ed                  # noqa: E402
import releasefmt as rf               # noqa: E402
import releasetool as rt              # noqa: E402
import updater_core as core           # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


SEED, PUB = ed.generate()
OTHER_SEED, _ = ed.generate()
CH, IID, PORT = "demo", "ins_test0001", 8001
T0 = 1_800_000_000


def sha(b):
    return hashlib.sha256(b).hexdigest()


def write_bundle(root: pathlib.Path, version: str, seq: int, files: dict, req="r1"):
    """Lay out a bundle the way build.py stages one, with its manifest."""
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
    man = {"format": 1, "app_version": version, "ui_build": f"{version}+{seq}", "build_seq": seq,
           "requirements_sha256": req, "channel": CH,
           "files": {rel: sha((root / rel).read_bytes()) for rel in files}}
    (root / "install_manifest.json").write_text(json.dumps(man))


OLD_FILES = {"backend/app/main.py": "print('old main')", "backend/app/old_only.py": "gone soon",
             "backend/channel.json": json.dumps({"channel": CH, "port": PORT, "data_dir": "ParaIQ-Demo", "app_name": "ParaIQ DEMO"}),
             "frontend/dist/index.html": "<html>old</html>", "launcher.pyw": "# launcher"}
NEW_FILES = {"backend/app/main.py": "print('NEW main')", "backend/app/new_only.py": "fresh",
             "backend/channel.json": OLD_FILES["backend/channel.json"],
             "frontend/dist/index.html": "<html>NEW</html>", "launcher.pyw": "# launcher",
             "updater/updater_core.py": "# new updater code"}


class FakeOps:
    def __init__(self, app: pathlib.Path):
        self.app = app
        self.running = True
        self.calls = []
        self.idle = True
        self.smoke_ok = True
        self.start_ok = True
        self.come_up = True          # the new files start answering
        self.uninstaller = True
        self.now = T0

    def sleep(self, s):
        self.now += s

    def _version(self):
        try:
            return json.loads((self.app / "install_manifest.json").read_text())["app_version"]
        except Exception:                                      # noqa: BLE001
            return None

    def app_health(self, port):
        if not self.running:
            return None
        return {"status": "ok", "version": self._version()}

    def app_idle(self, port):
        return None if not self.running else self.idle

    def smoke(self, staged, app):
        self.calls.append("smoke")
        return (True, "ok") if self.smoke_ok else (False, "ImportError: boom")

    def stop_app(self, app):
        self.calls.append("stop")
        self.running = False

    def start_app(self, app):
        self.calls.append("start")
        if not self.start_ok:
            return False
        self.running = True
        if not self.come_up:
            # simulates an old process / broken code: answers, but as the OLD version
            self._frozen = "0.0.0-stale"
        return True

    def spawn_uninstall(self, app, work):
        self.calls.append("uninstall")
        return self.uninstaller

    def spawn_delayed_rmdir(self, path):
        self.calls.append("delayed_rmdir")


class World:
    def __init__(self, tmp: pathlib.Path):
        self.tmp = tmp
        self.app = tmp / "Program Files" / "ParaIQ-Demo"
        self.data = tmp / "ProgramData" / "ParaIQ-Demo" / "data"
        self.work = tmp / "ProgramData" / "ParaIQ-Demo-Updater"
        write_bundle(self.app, "0.7.14", 100, OLD_FILES)
        (self.app / "python").mkdir(parents=True)
        (self.app / "python" / "python.exe").write_bytes(b"INTERPRETER")
        (self.data / "cases").mkdir(parents=True)
        (self.data / "cases" / "client-a.json").write_text("THE FIRM'S CLIENT")
        (self.data / "settings.json").write_text("{}")
        self.ops = FakeOps(self.app)
        self.clock_now = T0
        self.orders, self.releases, self.packages, self.reports = [], {}, {}, []
        self.net_down = False
        self.package_status = 200
        self.report_status = 200
        self.checks = 0
        self.release_cache = {}

    def publish(self, version="0.7.15", seq=200, files=None, req="r1", seed=SEED):
        stage = self.tmp / f"stage-{version}-{seq}"
        shutil.rmtree(stage, ignore_errors=True)
        (stage / "python").mkdir(parents=True)
        (stage / "python" / "python.exe").write_bytes(b"MUST NOT SHIP")
        write_bundle(stage, version, seq, files or NEW_FILES, req)
        out = self.tmp / f"rel-{version}-{seq}"
        r = rt.make_release(stage, out, seed, channel=CH, version=version, build_seq=seq, requirements_sha256=req)
        self.releases[version] = {"release_json": r["release_json"].read_text(), "sig": r["sig"].read_text()}
        self.packages[version] = r["zip"].read_bytes()
        return r

    def order(self, action="update", version="0.7.15", install_id=IID, **kw):
        o = rf.make_order(kw.pop("seed", SEED), action=action, install_id=install_id, channel=kw.pop("channel", CH),
                          version=version if action != "remove" else "", now=kw.pop("now", T0), **kw)
        self.orders.append({"order_b64": o["order_b64"], "sig": o["sig"]})
        return o["order"]

    def http(self, path, body, raw=False):
        if self.net_down:
            raise OSError("down")
        if path == "/v1/update/check":
            self.checks += 1
            return 200, {"ok": True, "orders": list(self.orders), "releases": self.releases}
        if path == "/v1/update/package":
            if self.package_status != 200:
                return self.package_status, {}
            return 200, self.packages[body["version"]]
        if path == "/v1/update/report":
            if self.report_status != 200:
                return self.report_status, {}
            self.reports.append(body)
            return 200, {"ok": True}
        return 404, {}

    def updater(self, ops=None):
        return core.Updater(app_dir=self.app, work_dir=self.work, data_root=self.data, public_key=PUB,
                            channel=CH, install_id=IID, port=PORT, http=self.http, ops=ops or self.ops,
                            clock=lambda: self.ops.now)

    def snapshot(self):
        out = {}
        for d, _, fs in os.walk(self.app):
            for f in fs:
                p = pathlib.Path(d) / f
                out[p.relative_to(self.app).as_posix()] = sha(p.read_bytes())
        return out

    def data_snapshot(self):
        return {p.relative_to(self.data).as_posix(): p.read_bytes() for p in self.data.rglob("*") if p.is_file()
                and p.name != core.NOTE_NAME}


def fresh():
    return World(pathlib.Path(tempfile.mkdtemp(prefix="updater-test-")))


def installed_version(w):
    return json.loads((w.app / "install_manifest.json").read_text())["app_version"]


print("\n-- a normal update ------------------------------------------------")
w = fresh()
w.publish()
w.order()
data_before = w.data_snapshot()
r = w.updater().run_once()
check("the update is applied", r["outcome"] == "ok", str(r))
check("the files are the new release", (w.app / "backend/app/main.py").read_text() == "print('NEW main')"
      and (w.app / "frontend/dist/index.html").read_text() == "<html>NEW</html>")
check("a new file arrives", (w.app / "backend/app/new_only.py").read_text() == "fresh")
check("the updater can update itself", (w.app / "updater/updater_core.py").read_text() == "# new updater code")
check("a file the new release dropped is removed", not (w.app / "backend/app/old_only.py").exists())
check("the manifest now says the new version", installed_version(w) == "0.7.15")
check("the interpreter is untouched", (w.app / "python/python.exe").read_bytes() == b"INTERPRETER")
check("the firm's data is byte-for-byte unchanged", w.data_snapshot() == data_before)
check("it stopped the app, tried the files, then started it",
      w.ops.calls == ["smoke", "stop", "start"], str(w.ops.calls))
check("it said so to the control plane", [x["outcome"] for x in w.reports] == ["ok"], str(w.reports))
check("…naming both versions", w.reports[0]["from_version"] == "0.7.14" and w.reports[0]["to_version"] == "0.7.15")
st = json.loads((w.work / "status.json").read_text())
check("a status file the app can read", st["state"] == "up to date" and st["installed_version"] == "0.7.15", str(st))
check("a backup of the old files is kept", (w.work / "backup" / "0.7.14-100" / "backend/app/main.py").is_file())
r2 = w.updater().run_once()
check("the same order is never run twice", r2["outcome"] == "none" and w.ops.calls.count("stop") == 1, str(r2))

print("\n-- what it refuses, before touching anything ------------------------")


def untouched(w, before, why):
    return w.snapshot() == before and "stop" not in w.ops.calls


w = fresh(); w.publish(); w.order()
before = w.snapshot()
pkg = bytearray(w.packages["0.7.15"]); pkg[len(pkg) // 2] ^= 0xFF
w.packages["0.7.15"] = bytes(pkg)
r = w.updater().run_once()
check("a damaged download is refused", r["outcome"] in ("failed", "refused") and untouched(w, before, "x"), str(r))

# a package whose zip hash matches the signed description, but a file inside does not match its signed hash
w = fresh(); r = w.publish(); w.order(); before = w.snapshot()
doc = json.loads(r["release_json"].read_text())
buf = io.BytesIO()
with zipfile.ZipFile(r["zip"]) as zin, zipfile.ZipFile(buf, "w") as zout:
    for n in zin.namelist():
        zout.writestr(n, b"print('TAMPERED')" if n == "backend/app/main.py" else zin.read(n))
doc["zip_sha256"] = sha(buf.getvalue()); doc["zip_size"] = len(buf.getvalue())
raw = json.dumps(doc, sort_keys=True).encode()
w.releases["0.7.15"] = {"release_json": raw.decode(), "sig": rf.sign_release(SEED, raw)}; w.packages["0.7.15"] = buf.getvalue()
r = w.updater().run_once()
check("a file whose content differs from its signed hash is refused, even when the zip itself matches",
      r["outcome"] == "refused" and untouched(w, before, "x"), str(r))

# a package with the same files but not the exact zip that was signed
w = fresh(); r = w.publish(); w.order(); before = w.snapshot()
buf = io.BytesIO()
with zipfile.ZipFile(r["zip"]) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zout:
    for n in zin.namelist():
        zout.writestr(n, zin.read(n))
w.packages["0.7.15"] = buf.getvalue()
r = w.updater().run_once()
check("a zip that is not the exact signed one is refused even if every file inside is right",
      r["outcome"] in ("failed", "refused") and untouched(w, before, "x"), str(r))

w = fresh(); w.publish(); w.order(); before = w.snapshot()
w.releases["0.7.15"]["release_json"] = w.releases["0.7.15"]["release_json"].replace("0.7.15", "0.7.16", 1)
r = w.updater().run_once()
check("a release description edited after signing is refused", r["outcome"] == "refused" and untouched(w, before, "x"), str(r))

w = fresh(); w.publish(seed=OTHER_SEED); w.order(); before = w.snapshot()
r = w.updater().run_once()
check("a release signed by another key is refused", r["outcome"] == "refused" and untouched(w, before, "x"), str(r))

w = fresh(); w.publish(); w.order(seed=OTHER_SEED); before = w.snapshot()
r = w.updater().run_once()
check("an order signed by another key is ignored", r["outcome"] == "none" and untouched(w, before, "x"), str(r))


def evil_package(w, members, version="0.7.15"):
    """A package whose files all match a (genuinely signed) description, except for what `members` adds."""
    r = w.publish()
    doc = json.loads(r["release_json"].read_text())
    buf = io.BytesIO()
    with zipfile.ZipFile(r["zip"]) as zin, zipfile.ZipFile(buf, "w") as zout:
        for n in zin.namelist():
            zout.writestr(n, zin.read(n))
        for name, data, attr in members:
            zi = zipfile.ZipInfo(name)
            zi.external_attr = attr << 16
            zout.writestr(zi, data)
    # re-sign a description that matches this evil zip's hash, as a compromised BUILD would
    doc["zip_sha256"] = sha(buf.getvalue()); doc["zip_size"] = len(buf.getvalue())
    for name, data, _ in members:
        doc["files"][name] = sha(data)
    raw = json.dumps(doc, sort_keys=True).encode()
    w.releases[version] = {"release_json": raw.decode(), "sig": rf.sign_release(SEED, raw)}
    w.packages[version] = buf.getvalue()


for label, member in [("a path that climbs out of the folder", ("../../evil.txt", b"x", 0o100644)),
                      ("an absolute path", ("/etc/evil", b"x", 0o100644)),
                      ("a drive path", ("C:/evil.txt", b"x", 0o100644)),
                      ("a backslash path", ("backend\\..\\evil", b"x", 0o100644)),
                      ("a file inside the interpreter folder", ("python/python.exe", b"EVIL", 0o100644)),
                      ("a link", ("backend/app/link", b"/etc/passwd", 0o120777))]:
    w = fresh(); evil_package(w, [member]); w.order(); before = w.snapshot()
    r = w.updater().run_once()
    check(f"a package with {label} is refused", r["outcome"] == "refused" and untouched(w, before, "x")
          and not (w.tmp / "evil.txt").exists(), str(r))

w = fresh(); w.publish(); w.order(); before = w.snapshot()
r0 = w.releases["0.7.15"]
doc = json.loads(r0["release_json"]); doc["files"]["backend/app/ghost.py"] = "0" * 64
raw = json.dumps(doc).encode(); w.releases["0.7.15"] = {"release_json": raw.decode(), "sig": rf.sign_release(SEED, raw)}
r = w.updater().run_once()
check("a file the signed list promises but the package lacks is refused", r["outcome"] in ("refused", "failed") and untouched(w, before, "x"), str(r))

w = fresh(); w.publish(version="0.7.15", seq=200); w.order(); before = w.snapshot()
w.ops.smoke_ok = False
r = w.updater().run_once()
check("new files that cannot even be imported are refused before the app is stopped",
      r["outcome"] == "refused" and untouched(w, before, "x") and "stop" not in w.ops.calls, str(r))

w = fresh(); w.publish(seq=50); w.order(); before = w.snapshot()
r = w.updater().run_once()
check("an OLDER release is refused (no downgrade attacks)", r["outcome"] == "refused" and untouched(w, before, "x"), str(r))
w = fresh(); w.publish(seq=50); w.order(allow_downgrade=True)
r = w.updater().run_once()
check("…unless a signed order says so", r["outcome"] == "ok", str(r))

w = fresh(); w.publish(req="DIFFERENT"); w.order(); before = w.snapshot()
r = w.updater().run_once()
check("a release that needs new libraries says 'run the full installer'", r["outcome"] == "needs_full_installer" and untouched(w, before, "x"), str(r))
check("…and tells the control plane", w.reports and w.reports[0]["outcome"] == "needs_full_installer")

print("\n-- orders that are not for this PC, or not yet ------------------------")
w = fresh(); w.publish(); w.order(install_id="ins_someone_else"); w.order(channel="live"); w.order(now=T0 - 9 * 86400)
r = w.updater().run_once()
check("another PC's, another channel's and an expired order are ignored", r["outcome"] == "none" and w.ops.calls == [], str(r))
w = fresh(); w.publish(); w.order(not_before=T0 + 3600)
r = w.updater().run_once()
check("an order that has not started yet waits", r["outcome"] == "none" and w.ops.calls == [])
w.ops.now = T0 + 3700
r = w.updater().run_once()
check("…and runs when its time comes", r["outcome"] == "ok", str(r))

print("\n-- it waits for a quiet moment ----------------------------------------")
w = fresh(); w.publish(); w.order(); w.ops.idle = False; before = w.snapshot()
r = w.updater().run_once()
check("while people are working it waits", r["outcome"] == "deferred" and untouched(w, before, "x"), str(r))
check("…and says so once, not every check", [x["outcome"] for x in w.reports] == ["deferred"])
r = w.updater().run_once()
check("…and still waits next time", r["outcome"] == "deferred" and [x["outcome"] for x in w.reports] == ["deferred"], str(r))
w.ops.now = T0 + 49 * 3600
r = w.updater().run_once()
check("…but not forever: after 48 hours it goes ahead", r["outcome"] == "ok", str(r))

print("\n-- when the new version does not come up ------------------------------")
w = fresh(); w.publish(); w.order(); before = w.snapshot()


class StaleOps(FakeOps):
    """The app 'starts' but answers as the OLD version: an old process, or broken new code."""
    def app_health(self, port):
        h = super().app_health(port)
        if h is not None and "start" in self.calls:
            h["version"] = "0.7.14"
        return h


w.ops = StaleOps(w.app)
r = w.updater().run_once()
check("an app that comes up as the OLD version triggers a rollback", r["outcome"] == "rolled_back", str(r))
check("every file is back exactly as it was", w.snapshot() == before)
check("…including the one the new release added, which is gone", not (w.app / "backend/app/new_only.py").exists())
check("the old app was started again", w.ops.calls[-1] == "start" and w.ops.calls.count("start") == 2, str(w.ops.calls))
check("the control plane is told it was rolled back", w.reports[-1]["outcome"] == "rolled_back")
check("the interpreter and the data were never touched", (w.app / "python/python.exe").read_bytes() == b"INTERPRETER"
      and (w.data / "cases/client-a.json").read_text() == "THE FIRM'S CLIENT")
for _ in range(3):
    w.ops.now += 100
    w.updater().run_once()
check("after three failed tries it stops trying the same order", sum(1 for x in w.reports if x["outcome"] == "rolled_back") == 3
      and w.updater().run_once()["outcome"] == "none")

w = fresh(); w.publish(); w.order(); before = w.snapshot()


class CrashOps(FakeOps):
    def start_app(self, app):
        self.calls.append("start")
        if self.calls.count("start") == 1:
            raise RuntimeError("could not start")
        return True


w.ops = CrashOps(w.app)
r = w.updater().run_once()
check("an exception while starting also rolls back", r["outcome"] == "rolled_back" and w.snapshot() == before, str(r))

w = fresh(); w.publish(); w.order(); w.ops.start_ok = False
r = w.updater().run_once()
check("with nobody signed in the files are still verified and the update counts", r["outcome"] == "ok_not_started" and installed_version(w) == "0.7.15", str(r))

print("\n-- repair -----------------------------------------------------------------")
w = fresh(); r0 = w.publish(version="0.7.14", seq=100, files=OLD_FILES); w.order("update", "0.7.15") if False else None
(w.app / "frontend/dist/index.html").write_text("<html>quarantined by antivirus</html>")
(w.app / "backend/app/main.py").unlink()
w.order("repair", "0.7.14")
r = w.updater().run_once()
check("a repair re-lays the files of the installed version", r["outcome"] == "ok"
      and (w.app / "backend/app/main.py").read_text() == "print('old main')"
      and (w.app / "frontend/dist/index.html").read_text() == "<html>old</html>", str(r))

print("\n-- removal ----------------------------------------------------------------")
w = fresh(); w.order("remove"); w.ops.idle = False
data_before = w.data_snapshot()
r = w.updater().run_once()
check("a signed removal is carried out even while people are working", r["outcome"] == "removed" and r["via"] == "uninstaller", str(r))
check("the app was stopped and the program's own uninstaller started", w.ops.calls == ["stop", "uninstall"], str(w.ops.calls))
check("the firm's data is untouched", w.data_snapshot() == data_before)
check("a note in the data folder says the licence ended and the data is theirs",
      "YOUR OWN INFORMATION" in (w.data / core.NOTE_NAME).read_text())
check("the control plane was told before anything was deleted", [x["outcome"] for x in w.reports] == ["removing"])
check("the same order cannot run again", w.updater().run_once()["outcome"] == "none")

w = fresh(); w.order("remove"); w.ops.uninstaller = False
data_before = w.data_snapshot()
r = w.updater().run_once()
check("with no uninstaller it deletes the program folder itself", r["via"] == "manual" and not w.app.exists(), str(r))
check("…and the firm's data is still there, byte for byte", w.data_snapshot() == data_before)
check("…and the leftover sweep was requested", "delayed_rmdir" in w.ops.calls)

for label, mutate in [
        ("the data folder INSIDE the program folder", lambda w: w.updater().__class__(app_dir=w.app, work_dir=w.work, data_root=w.app / "data",
                                                                                      public_key=PUB, channel=CH, install_id=IID, port=PORT, http=w.http, ops=w.ops, clock=lambda: T0)),
        ("the program folder INSIDE the data folder", lambda w: w.updater().__class__(app_dir=w.data / "app", work_dir=w.work, data_root=w.data,
                                                                                       public_key=PUB, channel=CH, install_id=IID, port=PORT, http=w.http, ops=w.ops, clock=lambda: T0)),
        ("the same folder for both", lambda w: w.updater().__class__(app_dir=w.app, work_dir=w.work, data_root=w.app,
                                                                      public_key=PUB, channel=CH, install_id=IID, port=PORT, http=w.http, ops=w.ops, clock=lambda: T0))]:
    w = fresh(); w.order("remove")
    (w.data / "app").mkdir(exist_ok=True); (w.data / "app" / "install_manifest.json").write_text("{}")
    (w.app / "data").mkdir(exist_ok=True); (w.app / "data" / "precious.txt").write_text("PRECIOUS")
    up = mutate(w)
    before_all = {p: p.read_bytes() for p in list(w.data.rglob("*")) + list(w.app.rglob("*")) if p.is_file()}
    r = up.run_once()
    after_all = {p: p.read_bytes() for p in list(w.data.rglob("*")) + list(w.app.rglob("*")) if p.is_file() and p.name != core.NOTE_NAME}
    check(f"removal REFUSES when it finds {label}", r["outcome"] == "refused" and after_all == {k: v for k, v in before_all.items()}
          and "uninstall" not in w.ops.calls and "stop" not in w.ops.calls, str(r))

w = fresh(); shutil.rmtree(w.app); w.app.mkdir(parents=True); (w.app / "notes.txt").write_text("not an install")
w.order("remove")
r = w.updater().run_once()
check("a folder that does not look like an install is never removed", r["outcome"] == "refused" and (w.app / "notes.txt").exists(), str(r))

w = fresh(); w.publish(); w.order(); w.order("remove")
r = w.updater().run_once()
check("removal outranks an update", r["outcome"] == "removed", str(r))

w = fresh(); rm = w.order("remove", install_id="ins_someone_else")
r = w.updater().run_once()
check("a removal for another PC does nothing", r["outcome"] == "none" and w.ops.calls == [] and w.app.exists(), str(r))

print("\n-- trouble on the network ---------------------------------------------")
w = fresh(); w.publish(); w.order(); w.net_down = True; before = w.snapshot()
r = w.updater().run_once()
check("offline: nothing happens and it says so", r["outcome"] == "offline" and w.snapshot() == before
      and json.loads((w.work / "status.json").read_text())["state"] == "offline", str(r))

w = fresh(); w.publish(); w.order(); w.package_status = 500; before = w.snapshot()
r = w.updater().run_once()
check("a failed download is retried later, not given up on", r["outcome"] == "failed" and w.snapshot() == before, str(r))
w.package_status = 200
r = w.updater().run_once()
check("…and the next check succeeds", r["outcome"] == "ok", str(r))

w = fresh(); w.publish(); w.order(); w.report_status = 503
r = w.updater().run_once()
check("if the report cannot be sent the update still happens", r["outcome"] == "ok" and installed_version(w) == "0.7.15")
w.report_status = 200
w.updater().run_once()
check("…and the report is delivered on a later check", [x["outcome"] for x in w.reports] == ["ok"], str(w.reports))

print("\n-- small things -------------------------------------------------------------")
check("scrub removes Windows paths", "C:\\Users" not in core.scrub("failed C:\\Users\\bob\\x.py now"))
check("scrub removes emails", "@" not in core.scrub("mail bob@firm.com now"))
check("scrub removes unix paths", "/home/bob" not in core.scrub("at /home/bob/app/x.py"))
check("scrub caps the length", len(core.scrub("x" * 5000)) <= 300)
try:
    core.safe_member("backend/app/ok.py")
    ok = True
except core.Refusal:
    ok = False
check("an ordinary path is accepted", ok)
rel = rt.make_release  # the packer itself keeps python\ out
w = fresh(); r = w.publish()
names = zipfile.ZipFile(r["zip"]).namelist()
check("the packer never ships the interpreter", not any(n.startswith("python/") for n in names), str(names))
check("…and includes the manifest", "install_manifest.json" in names)
check("the release description lists every file it ships",
      set(json.loads(r["release_json"].read_text())["files"]) == set(names))

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
