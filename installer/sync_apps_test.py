#!/usr/bin/env python3
"""sync_apps.py: the demo app and the live app stay in step on purpose.

    python sync_apps_test.py

WHAT THIS GUARDS. Promote overwrites the folder clients' installers are built
from, so every way it could do the wrong thing is checked on throwaway folders:
copying the one file that makes the demo the demo, running the wrong way round,
moving untested code, silently deleting something live-only, or reporting
"in sync" while files differ.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))
import sync_apps as S                                       # noqa: E402
from app import channel                                     # noqa: E402

PASS, FAIL = [], []


def check(name, got, want=True, detail=""):
    ok = got == want
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        print(f"         got  {got!r}\n         want {want!r}" + (f"\n         {detail}" if detail else ""))


def make_repo(root: Path, chan: dict, files: dict, version="0.7.6"):
    (root / "backend" / "app").mkdir(parents=True, exist_ok=True)
    (root / "backend" / "channel.json").write_text(json.dumps(chan, indent=2), encoding="utf-8")
    (root / "backend" / "app" / "version.py").write_text(f'APP_VERSION = "{version}"\n', encoding="utf-8")
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
    return root


BASE = {"backend/app/main.py": "print('hi')\n", "backend/app/lease.py": "lease v1\n",
        "installer/launcher.pyw": "launch\n", "README.md": "readme\n"}


def pair(tmp: Path, demo_files=None, live_files=None, dv="0.7.6", lv="0.7.6"):
    live = make_repo(tmp / "paraplanner-platform", channel.LIVE_DEFAULTS, {**BASE, **(live_files or {})}, lv)
    demo = make_repo(tmp / "paraplanner-demo", channel.DEMO_DEFAULTS, {**BASE, **(demo_files or {})}, dv)
    return demo, live


def ns(**kw):
    base = dict(live=None, demo=None, no_workers=True, apply=False, prune=False,
                skip_tests=False, yes=False, file=None, to=None)
    base.update(kw)
    return argparse.Namespace(**base)


def run(fn, here: Path, args, **kw):
    S.HERE = here
    buf = io.StringIO()
    err = None
    try:
        code = fn(args, out=lambda s="": buf.write(str(s) + "\n"), **kw)
    except S.SyncError as exc:
        code, err = 2, str(exc)
    return code, buf.getvalue(), err


def tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


always_ok = lambda root: 0                      # noqa: E731
never_ok = lambda root: 1                       # noqa: E731

# --------------------------------------------------------------------------- #
print("\n-- what counts as a difference ------------------------------------")
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    demo, live = pair(t, demo_files={
        "backend/app/lease.py": "lease v2\n",                       # changed
        "backend/app/new.py": "new\n",                              # added
        "README.md": "readme\r\n",                                  # same, other line endings
        # never compared
        "frontend/dist/index.html": "built", "node_modules/x/y.js": "x", "installer/build/c.iss": "x",
        "backend/app/__pycache__/m.pyc": b"\x00", "backend/.env": "KEY=1", "settings.json": "{}",
        "backend/app/old.py.bak": "bak", "_backup-2026/a.py": "x", "ParaIQ-targets.json": "{}",
    }, live_files={"only_live.py": "x"})
    d = S.compare(demo, live)
    check("a modified file is CHANGED", d.changed, ["backend/app/lease.py"])
    check("a new file is ADDED", d.added, ["backend/app/new.py"])
    check("a live-only file is reported, not hidden", d.only_live, ["only_live.py"])
    check("line endings alone are not a difference", "README.md" in d.same, True)
    ignored = [r for r in d.added + d.changed if any(s in r for s in
               ("dist", "node_modules", "build", "pycache", ".env", "settings.json", ".bak", "_backup", "targets"))]
    check("build output, caches, secrets, backups are never compared", ignored, [])
    check("the channel file is never compared (it IS the difference)",
          any(r == "backend/channel.json" for r in d.same + d.changed + d.added + d.only_live), False)

# --------------------------------------------------------------------------- #
print("\n-- folders the right way round ------------------------------------")
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    demo, live = pair(t)
    S.HERE = demo
    d_, l_ = S.resolve_pair(demo, None, None)
    check("demo and live are found as siblings", (d_.name, l_.name), ("paraplanner-demo", "paraplanner-platform"))
    S.HERE = live
    d_, l_ = S.resolve_pair(live, None, None)
    check("from the live folder too", (d_.name, l_.name), ("paraplanner-demo", "paraplanner-platform"))

    try:
        S.resolve_pair(demo, str(demo), None)
        msg = None
    except S.SyncError as e:
        msg = str(e)
    check("pointing --live at the demo folder is refused", msg is not None, True)

    # a demo that shares a port with live cannot be installed beside it
    clash = dict(channel.DEMO_DEFAULTS, port=8000)
    (demo / "backend" / "channel.json").write_text(json.dumps(clash), encoding="utf-8")
    try:
        S.resolve_pair(demo, None, None)
        msg = None
    except S.SyncError as e:
        msg = str(e)
    check("a demo sharing a port with live is refused, naming it", "port" in (msg or ""), True, str(msg))

    (demo / "backend" / "channel.json").unlink()
    try:
        S.resolve_pair(demo, None, None)
        msg = None
    except S.SyncError as e:
        msg = str(e)
    check("a folder with no channel.json is refused with the reason", "channel.json" in (msg or ""), True)

# --------------------------------------------------------------------------- #
print("\n-- status ---------------------------------------------------------")
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    demo, live = pair(t, demo_files={"backend/app/lease.py": "lease v2\n"}, dv="0.7.7")
    code, text, _ = run(S.cmd_status, demo, ns())
    check("status exits 0", code, 0)
    # lease.py changed, and version.py moved with it: two files.
    check("says demo is ahead and by how many", "ahead of live by 2 file" in text, True, text)
    check("names the changed file", "lease.py" in text, True)
    check("and the version file that moved with it", "version.py" in text, True)
    check("shows both versions", "0.7.7" in text and "0.7.6" in text, True)
    check("states the isolation", "isolation: OK" in text, True)

    demo2, live2 = pair(Path(tempfile.mkdtemp(prefix="sa-")), dv="0.7.6", lv="0.7.6")
    code, text, _ = run(S.cmd_status, demo2, ns())
    check("identical folders say in sync", "in sync" in text, True, text)
    check("and without the Worker check do not claim the Workers match", "live Worker" in text, False, text)

    d3, l3 = pair(Path(tempfile.mkdtemp(prefix="sa-")), demo_files={"README.md": "different\n"})
    code, text, _ = run(S.cmd_status, d3, ns())
    check("same version but different code is called out", "carry one number" in text, True, text)

# --------------------------------------------------------------------------- #
print("\n-- status: the Workers --------------------------------------------")
with tempfile.TemporaryDirectory() as t:
    demo, live = pair(Path(t))
    same = lambda: {"result": {"models": {"same": True}, "kits": {"same": True}, "worker": {"same": True}}}    # noqa: E731
    diff = lambda: {"result": {"models": {"same": False}, "kits": {"same": True}, "worker": {"same": False}}}   # noqa: E731
    boom = lambda: (_ for _ in ()).throw(RuntimeError("no network"))                                         # noqa: E731
    skip = lambda: {"skipped": "No targets file"}                                                           # noqa: E731

    _, text, _ = run(S.cmd_status, demo, ns(no_workers=False), worker_check=same)
    check("app and Workers both matching is the full 'in sync'", "RESULT  in sync" in text, True, text)
    _, text, _ = run(S.cmd_status, demo, ns(no_workers=False), worker_check=diff)
    check("a differing Worker setting is listed", "DIFFERENT  models" in text and "DIFFERENT  worker" in text, True, text)
    check("and the result no longer claims everything is in sync", "RESULT  in sync" in text, False)
    check("and points at promote.py", "promote.py --from demo --to live" in text, True)
    _, text, _ = run(S.cmd_status, demo, ns(no_workers=False), worker_check=boom)
    check("an unreachable Worker does not crash status", "not checked" in text, True, text)
    _, text, _ = run(S.cmd_status, demo, ns(no_workers=False), worker_check=skip)
    check("no targets file is said plainly", "No targets file" in text, True, text)

# --------------------------------------------------------------------------- #
print("\n-- diff -----------------------------------------------------------")
with tempfile.TemporaryDirectory() as t:
    demo, live = pair(Path(t), demo_files={"backend/app/lease.py": "lease v2\n"})
    code, text, _ = run(S.cmd_diff, demo, ns(file="backend\\app\\lease.py"))
    check("diff shows the removed and added line", "-lease v1" in text and "+lease v2" in text, True, text)
    code, text, _ = run(S.cmd_diff, demo, ns(file="README.md"))
    check("an unchanged file says so", "identical" in text, True)

# --------------------------------------------------------------------------- #
print("\n-- promote: nothing happens without a clear yes -------------------")
with tempfile.TemporaryDirectory() as t:
    demo, live = pair(Path(t), demo_files={"backend/app/lease.py": "lease v2\n", "backend/app/new.py": "new\n"},
                      live_files={"only_live.py": "keep me"}, dv="0.7.7")
    before = tree(live)

    code, text, _ = run(S.cmd_promote, demo, ns(), preflight=always_ok)
    check("a dry run lists what would move", "will UPDATE" in text and "will ADD" in text, True, text)
    check("a dry run changes nothing", tree(live), before)

    asked = []
    code, text, _ = run(S.cmd_promote, demo, ns(apply=True), ask=lambda q: (asked.append(q), "yes")[1], preflight=always_ok)
    check("anything but LIVE stops it", code, 1)
    check("and changes nothing", tree(live), before)
    check("the question says it changes the live folder", "LIVE" in asked[0], True)

    code, text, _ = run(S.cmd_promote, demo, ns(apply=True), ask=lambda q: "live", preflight=always_ok)
    check("lower-case 'live' is not enough", (code, tree(live)), (1, before))

    code, text, _ = run(S.cmd_promote, demo, ns(apply=True), ask=lambda q: "LIVE", preflight=never_ok)
    check("failing demo tests block the move", code, 3)
    check("and nothing was changed", tree(live), before)

# --------------------------------------------------------------------------- #
print("\n-- promote: the move itself ---------------------------------------")
with tempfile.TemporaryDirectory() as t:
    demo, live = pair(Path(t), demo_files={"backend/app/lease.py": "lease v2\n", "backend/app/new.py": "new\n"},
                      live_files={"only_live.py": "keep me"}, dv="0.7.7")
    live_channel = (live / "backend" / "channel.json").read_bytes()
    code, text, _ = run(S.cmd_promote, demo, ns(apply=True), ask=lambda q: "LIVE", preflight=always_ok)
    check("promote succeeds", code, 0, text)
    check("changed file copied", (live / "backend/app/lease.py").read_text(), "lease v2\n")
    check("new file copied", (live / "backend/app/new.py").read_text(), "new\n")
    check("the version moved with the code", S.read_version(live), "0.7.7")
    check("a live-only file is left alone by default", (live / "only_live.py").read_text(), "keep me")
    check("live's channel.json is untouched (live stays live)", (live / "backend/channel.json").read_bytes(), live_channel)
    check("live still says it is live", channel.load(live / "backend/channel.json").channel, "live")
    backups = list(live.glob("_promote-backup-*"))
    check("one backup folder was made", len(backups), 1)
    check("it holds the file that was overwritten", (backups[0] / "backend/app/lease.py").read_text(), "lease v1\n")
    after = S.compare(demo, live)
    check("only the live-only file still differs", (after.changed, after.added, after.only_live), ([], [], ["only_live.py"]))
    check("it names the build steps", "python build.py" in text, True)

    # run again: nothing left
    code, text, _ = run(S.cmd_promote, demo, ns(apply=True), ask=lambda q: "LIVE", preflight=always_ok)
    check("promoting again finds nothing to do", "Nothing to move" in text, True, text)

    # backup folders are not themselves compared or promoted
    check("promote's own backup folder is ignored by status", [r for r in S.snapshot(live) if "_promote-backup" in r], [])

with tempfile.TemporaryDirectory() as t:
    demo, live = pair(Path(t), live_files={"only_live.py": "x"})
    code, text, _ = run(S.cmd_promote, demo, ns(apply=True, prune=True), ask=lambda q: "LIVE", preflight=always_ok)
    check("--prune removes a live-only file", (live / "only_live.py").exists(), False, text)
    bk = list(live.glob("_promote-backup-*"))
    check("and backs it up first", bool(bk) and (bk[0] / "only_live.py").read_text() == "x", True)

with tempfile.TemporaryDirectory() as t:
    demo, live = pair(Path(t), demo_files={"frontend/src/App.jsx": "x", "kit-service/worker.js": "w"})
    code, text, _ = run(S.cmd_promote, demo, ns(apply=True, skip_tests=True), ask=lambda q: "LIVE")
    check("--skip-tests runs no tests at all and says so", "Skipping" in text, True)
    check("screens changed -> tells you to rebuild the frontend", "npm run build" in text, True, text)
    check("worker.js changed -> reminds you to paste it", "paste it into the LIVE" in text, True, text)

with tempfile.TemporaryDirectory() as t:
    demo, live = pair(Path(t), demo_files={"backend/app/lease.py": "lease v2\n"})
    calls = []
    def flaky(root):
        calls.append(root.name)
        return 0 if root.name == "paraplanner-demo" else 1
    code, text, _ = run(S.cmd_promote, demo, ns(apply=True), ask=lambda q: "LIVE", preflight=flaky)
    check("demo tests run before live's", calls, ["paraplanner-demo", "paraplanner-platform"])
    check("live tests failing after the copy is reported with the backup path", code == 5 and "_promote-backup" in text, True, text)

# --------------------------------------------------------------------------- #
print("\n-- promote only runs from the demo folder -------------------------")
with tempfile.TemporaryDirectory() as t:
    demo, live = pair(Path(t), demo_files={"backend/app/lease.py": "lease v2\n"})
    before = tree(live)
    code, text, err = run(S.cmd_promote, live, ns(apply=True), ask=lambda q: "LIVE", preflight=always_ok)
    check("from the live folder it refuses", code, 2)
    check("and says why", "demo -> live only" in (err or ""), True)
    check("and changes nothing", tree(live), before)

# --------------------------------------------------------------------------- #
print("\n-- seed: making the demo app from the live app -------------------")
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    live = make_repo(t / "paraplanner-platform", channel.LIVE_DEFAULTS,
                     {**BASE, "frontend/dist/index.html": "built", "frontend/node_modules/x/y.js": "nm",
                      "backend/app/__pycache__/m.pyc": b"\x00", "backend/.env": "SECRET=1",
                      "installer/.cache/python.zip": "zip", "settings.json": "{}"})
    dest = t / "paraplanner-demo"
    code, text, err = run(S.cmd_seed, live, ns(to=str(dest)))
    check("seed succeeds", code, 0, f"{text}{err}")
    c = channel.load(dest / "backend" / "channel.json")
    check("the copy is the DEMO channel", c.channel, "demo")
    check("with the demo's own port and data folder", (c.port, c.data_dir), (8001, "ParaIQ-Demo"))
    check("source files were copied", (dest / "backend/app/main.py").read_text(), "print('hi')\n")
    check("the built screens were copied so it can build straight away", (dest / "frontend/dist/index.html").exists(), True)
    check("and the installer's download cache", (dest / "installer/.cache/python.zip").exists(), True)
    check("node_modules was not copied", (dest / "frontend/node_modules").exists(), False)
    check("secrets, caches and settings were not copied",
          [p for p in ("backend/.env", "settings.json", "backend/app/__pycache__") if (dest / p).exists()], [])
    check("live's channel.json is untouched", channel.load(live / "backend/channel.json").channel, "live")
    check("the new pair passes the isolation check", S.resolve_pair(live, None, str(dest))[0].name, "paraplanner-demo")
    S.HERE = live
    d = S.compare(dest, live)
    check("seeded demo is identical to live in everything compared", d.identical, True, str(d.__dict__))

    code, text, err = run(S.cmd_seed, live, ns(to=str(dest)))
    check("seeding onto a folder that exists is refused", code, 2)
    check("and says to move the old one", "not empty" in (err or ""), True)

    code, text, err = run(S.cmd_seed, dest, ns(to=str(t / "other")))
    check("seeding from the demo folder is refused", code, 2)

    code, text, err = run(S.cmd_seed, live, ns(to=str(live / "inside")))
    check("a demo folder inside the live folder is refused", code, 2)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
