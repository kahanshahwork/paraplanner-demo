#!/usr/bin/env python3
"""go_live.py - take the tested DEMO to LIVE, with a backup and a way back.

    python go_live.py --compliance off          checks only; changes nothing
    python go_live.py --compliance off --go     do it (asks you to type LIVE)
    python go_live.py --rollback <backup folder>

It refuses to start unless the trial on the DEMO copy has passed for this exact code.
--compliance says whether the compliance check is given to clients: "off" leaves its
kits and models off the live Worker. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

DEMO = Path(__file__).resolve().parent
sys.path[:0] = [str(DEMO / "backend"), str(DEMO / "kit-service"), str(DEMO)]

import targets  # noqa: E402
import sync_apps  # noqa: E402
from app import channel  # noqa: E402

AIQ = "AdviserIQ" in channel.load(DEMO / "backend" / "channel.json").app_name
SLUG = "adviseriq" if AIQ else "paraiq"
LIVE = DEMO.parent / ("adviseriq-platform" if AIQ else "paraplanner-platform")
KB = DEMO.parent / ("adviseriq-knowledgebase" if AIQ else "paraplanner-knowledgebase")
ISS = "adviseriq.iss" if AIQ else "paraplanner.iss"
ISCC = r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"


class Stop(Exception):
    """Said to the person, in words they can act on."""


def say(text):
    print(text, flush=True)


def run(what, cmd, cwd=None):
    say(f"\n== {what}")
    if subprocess.run(cmd, cwd=str(cwd or DEMO), shell=False).returncode:
        raise Stop(f"{what} failed.")


def trial_problem(result_file: Path, version: str, commit: str) -> str:
    """'' when the recorded trial allows going live."""
    if not result_file.is_file():
        return "No trial result is recorded. Start the DEMO app and run:  python trial\\run_trial.py"
    r = json.loads(result_file.read_text(encoding="utf-8"))
    if not r.get("passed"):
        return "The recorded trial did not pass. Fix what it names and run it again."
    if r.get("version") != version or r.get("commit") != commit:
        return "The code changed since the trial passed. Run the trial again on this code."
    return ""


def head(repo: Path) -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo), capture_output=True, text=True).stdout.strip()


def is_compliance(name: str) -> bool:
    return name.startswith("compliance")


def npm():
    return shutil.which("npm") or "npm"


# ------------------------------------------------------------------ checks ---
def check_everything():
    version = sync_apps.read_version(DEMO)
    why = trial_problem(DEMO / "trial" / "result.json", version, head(DEMO))
    if why:
        raise Stop(why)
    if channel.load(DEMO / "backend" / "channel.json").is_live:
        raise Stop("Run this from the DEMO folder.")
    fresh = not (LIVE / "backend" / "app").is_dir()
    if fresh and not AIQ:
        raise Stop(f"The live folder {LIVE} is missing.")
    if not fresh and not channel.load(LIVE / "backend" / "channel.json").is_live:
        raise Stop(f"{LIVE} does not say it is the live app (backend\\channel.json).")
    if not KB.is_dir():
        raise Stop(f"The knowledge base folder {KB} is missing.")
    ts = targets.load_targets()
    if "demo" not in ts or "live" not in ts:
        raise Stop(f"{targets.targets_path()} needs a 'demo' and a 'live' entry, each with url and secret."
                   + (" AdviserIQ's live Worker is set up with kit-service\\SETUP.md." if AIQ else ""))
    if ts["demo"].url == ts["live"].url:
        raise Stop("Demo and live are the same Worker address.")
    states = {n: targets.admin_call(ts[n], "GET", "/admin/status") for n in ("demo", "live")}
    for n, s in states.items():
        if s.get("channel") != n:
            raise Stop(f"The '{n}' address answers as channel '{s.get('channel')}'. That is the wrong Worker.")
    say(f"Trial passed for version {version}.")
    say(f"Demo Worker {ts['demo'].url} (build {states['demo'].get('worker_build')})")
    say(f"Live Worker {ts['live'].url} (build {states['live'].get('worker_build')})")
    say(f"Live app folder {LIVE}" + ("  (will be created)" if fresh else f"  (version {sync_apps.read_version(LIVE)})"))
    return version, ts, fresh


# ------------------------------------------------------------------ backup ---
def backup(ts, fresh) -> Path:
    to = Path("C:/_archive" if sys.platform == "win32" else Path.home() / "_archive") / f"golive-{SLUG}-{time.strftime('%Y%m%d-%H%M%S')}"
    to.mkdir(parents=True)
    say(f"\n== Backing up to {to}")
    if not fresh:
        shutil.copytree(LIVE, to / "app", ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", ".git", "_promote-backup-*"))
        worker = LIVE / "kit-service" / "worker.js"
        if worker.is_file():
            shutil.copy2(worker, to / "worker-before.js")
    live = ts["live"]
    saved = {"status": targets.admin_call(live, "GET", "/admin/status"),
             "models": targets.admin_call(live, "GET", "/admin/models").get("models") or {},
             "providers": targets.admin_call(live, "GET", "/admin/model-providers").get("providers") or {},
             "demo_commit": head(DEMO), "knowledge_commit": head(KB)}
    (to / "live-worker.json").write_text(json.dumps(saved, indent=2), encoding="utf-8")
    return to


def backup_kits(ts, to: Path):
    """Needs the new worker.js, which can hand a published kit back to its admin."""
    say("\n== Saving the live Worker's kits before replacing them")
    kits = targets.admin_call(ts["live"], "GET", "/admin/status").get("kits") or {}
    (to / "kits").mkdir(exist_ok=True)
    for name, meta in kits.items():
        if (meta or {}).get("published", True) and (meta or {}).get("sha256"):
            got = targets.admin_call(ts["live"], "GET", f"/admin/kits/{name}")
            (to / "kits" / f"{name}.json").write_text(json.dumps(got), encoding="utf-8")
            say(f"  {name}")


# -------------------------------------------------------------------- steps ---
def move_app(fresh):
    if fresh:
        say(f"\n== Creating the live app folder {LIVE}")
        for rel in sync_apps.list_files(DEMO):
            if rel != sync_apps.CHANNEL_FILE and not rel.startswith("trial/"):
                (LIVE / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(DEMO / rel, LIVE / rel)
        (LIVE / "backend" / "channel.json").write_text(json.dumps(channel.validate(dict(channel.LIVE_DEFAULTS)).as_dict(), indent=2) + "\n", encoding="utf-8")
    else:
        run("Copying the demo's code to live", [sys.executable, "sync_apps.py", "promote", "--apply", "--yes", "--skip-tests"])


def build_app():
    run("Installing screen packages", [npm(), "ci"], LIVE / "frontend")
    run("Building the screens", [npm(), "run", "build"], LIVE / "frontend")
    run("Testing the live copy", [sys.executable, "preflight.py"], LIVE)
    run("Building the installer files", [sys.executable, "build.py"], LIVE / "installer")
    run("Compiling the installer", [ISCC, ISS], LIVE / "installer")


def paste_worker(ts):
    want = next(line.split('"')[1] for line in (DEMO / "kit-service" / "worker.js").read_text(encoding="utf-8").splitlines()
                if line.startswith("const WORKER_BUILD"))
    status = targets.admin_call(ts["live"], "GET", "/admin/status")
    if status.get("worker_build") != want:
        say("\n== Updating the LIVE Worker (the one step that is by hand)")
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Get-Content '{DEMO / 'kit-service' / 'worker.js'}' -Raw -Encoding UTF8 | Set-Clipboard"], check=True)
        say(f"The new worker.js is on your clipboard. In Cloudflare open the LIVE Worker at {ts['live'].url},")
        say("choose Edit code, select all, paste, Deploy, promote to 100%.")
        input("Press Enter when it is deployed ")
        status = targets.admin_call(ts["live"], "GET", "/admin/status")
        if status.get("worker_build") != want or status.get("channel") != "live":
            raise Stop(f"The live Worker reports build '{status.get('worker_build')}', expected '{want}'.")


def publish(ts, compliance: bool):
    publisher = [sys.executable, "kit-service/publish_kits.py", "--target", "live", "--yes"]
    if AIQ:
        sys.path.insert(0, str(DEMO / "kit-service"))
        import publish_kits
        names = [n for n in publish_kits.available(publish_kits.kb_dir(str(KB))) if compliance or not is_compliance(n)]
        run("Publishing the kits to live", publisher + ["--kb", str(KB), "--only", ",".join(names)])
    else:
        run("Publishing the kits to live", publisher)
        if compliance:
            run("Publishing the compliance kits to live", publisher + ["--compliance", "--kb", str(KB)])


def copy_models(ts, compliance: bool):
    say("\n== Giving live the same models as demo (prices are left as they are)")
    for path, key in (("/admin/models", "models"), ("/admin/model-providers", "providers")):
        value = targets.admin_call(ts["demo"], "GET", path).get(key) or {}
        if key == "models" and not compliance:
            value = {task: v for task, v in value.items() if not is_compliance(task)}
        if value:
            targets.admin_call(ts["live"], "POST", path, {key: value})


def rollback(folder: Path):
    if not (folder / "live-worker.json").is_file():
        raise Stop(f"{folder} is not a go-live backup.")
    ts = targets.load_targets()
    if input("This puts LIVE back as it was before that go-live. Type LIVE to continue: ").strip() != "LIVE":
        raise Stop("Nothing was changed.")
    saved = json.loads((folder / "live-worker.json").read_text(encoding="utf-8"))
    for f in sorted((folder / "kits").glob("*.json")) if (folder / "kits").is_dir() else []:
        targets.admin_call(ts["live"], "PUT", f"/admin/kits/{f.stem}", json.loads(f.read_text(encoding="utf-8")))
        say(f"kit restored: {f.stem}")
    for path, key in (("/admin/models", "models"), ("/admin/model-providers", "providers")):
        if saved.get(key):
            targets.admin_call(ts["live"], "POST", path, {key: saved[key]})
    if (folder / "app").is_dir():
        keep = set(sync_apps.list_files(folder / "app"))
        for rel in sync_apps.list_files(LIVE):
            if rel not in keep:
                (LIVE / rel).unlink()
        shutil.copytree(folder / "app", LIVE, dirs_exist_ok=True)
        say(f"app files restored in {LIVE}")
    say("\nLast step by hand: in Cloudflare open the LIVE Worker, Deployments, choose the version from before, Roll back.")
    say("If clients already have the new installer, give them the previous one again.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Take the tested demo to live.")
    ap.add_argument("--compliance", choices=("on", "off"), help="give clients the compliance check or not")
    ap.add_argument("--go", action="store_true", help="do it; without this only the checks run")
    ap.add_argument("--rollback", type=Path, metavar="FOLDER")
    a = ap.parse_args(argv)
    try:
        if a.rollback:
            rollback(a.rollback)
            return 0
        if not a.compliance:
            raise Stop("Say  --compliance off  or  --compliance on.")
        _, ts, fresh = check_everything()
        say(f"Compliance check for clients: {a.compliance.upper()}")
        if not a.go:
            say("\nAll checks pass. Nothing was changed. Run again with --go to do it.")
            return 0
        if input("\nThis changes what clients get. Type LIVE to continue: ").strip() != "LIVE":
            raise Stop("Nothing was changed.")
        to = backup(ts, fresh)
        try:
            move_app(fresh)
            build_app()                       # all of this before the live Worker is touched
            paste_worker(ts)
            backup_kits(ts, to)
            publish(ts, a.compliance == "on")
            copy_models(ts, a.compliance == "on")
        except (Stop, targets.TargetError, subprocess.CalledProcessError, SystemExit) as exc:
            say(f"\nSTOPPED: {exc}\nTo put live back:  python {DEMO / 'go_live.py'} --rollback {to}")
            return 1
        say(f"\nLive. The installer is in {LIVE / 'installer'}. Backup and way back: {to}")
        return 0
    except (Stop, targets.TargetError, sync_apps.SyncError) as exc:
        say(f"\nSTOPPED: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
