"""
The updater: how a client's ParaIQ is updated, repaired and removed from the
supplier's side, without anybody at the firm running anything.

WHERE IT RUNS
As a scheduled task under the SYSTEM account (created by the installer), every
few hours and at start-up. It has to be SYSTEM because the program lives in
Program Files, which an ordinary user cannot change - and ParaIQ must keep running
for ordinary users. It is a short-lived program: wake, ask, act, exit.

WHAT IT TRUSTS
Only a signature, made with the supplier's private key, checked against the public
key that ships inside it. It does not trust the Worker, the network, the licence
key, or any file in the firms' data folder. A hacked Worker can ask it to do
nothing it could not already be told by the supplier's own signature, which it
cannot forge. (See releasefmt.py for the rules an order must pass.)

WHAT IT DOES
  update   download the signed release -> check it -> unpack to a staging folder ->
           prove it imports -> wait until nobody is mid-run -> stop the app ->
           back up what it will replace -> replace the files -> prove they are the
           right files -> start the app -> prove the NEW version answers.
           ANY failure after the app was stopped puts the old files back and starts
           the old app, and says so.
  repair   the same, to the version already installed. Re-lays every file.
  remove   stop the app and run the program's own uninstaller. THE FIRM'S DATA
           FOLDER IS NEVER TOUCHED, and the code refuses to remove anything if the
           data folder could be inside the program folder.

WHAT IT NEVER DOES
  * replace python\\ (the interpreter) - a change that needs that is a full installer;
  * install an older release than the one installed, unless a signed order says so;
  * act on an order for another PC, another channel, an expired order, or the same
    order twice;
  * delete or alter anything outside the program folder and its own work folder.

STANDARD LIBRARY ONLY, and every touch of Windows goes through `ops`, which the
tests replace. That is how the whole of this file is tested on a machine that is
not Windows - and, equally, what that testing does NOT prove: the real
process-stopping, starting the app in the user's session, Task Scheduler and the
Inno uninstaller are only exercised on a real PC.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path
from typing import Callable, Optional

try:
    import releasefmt as rf
except ImportError:                                            # pragma: no cover
    from . import releasefmt as rf                             # type: ignore

UPDATER_VERSION = 1
MANIFEST = "install_manifest.json"
NEVER_TOUCH = ("python/",)
MAX_FILES = 20000
MAX_UNPACKED = 600 * 1024 * 1024
MAX_ATTEMPTS = 3
MAX_DEFER_HOURS = 48
HEALTH_WAIT_SECONDS = 90
KEEP_BACKUPS = 2
NOTE_NAME = "README - ParaIQ licence ended.txt"


class Refusal(Exception):
    """This is not something to act on. `permanent` ones are not retried."""

    def __init__(self, msg: str, permanent: bool = True):
        super().__init__(msg)
        self.permanent = permanent


def scrub(text, limit: int = 300) -> str:
    """Keep a message useful but harmless: no paths, no addresses."""
    t = str(text)
    t = re.sub(r"[A-Za-z]:[\\/][^\s'\"]+", "<path>", t)
    t = re.sub(r"(?:/[A-Za-z0-9._-]+){2,}", "<path>", t)
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>", t)
    return t.replace("\n", " ")[:limit]


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def safe_member(name: str) -> str:
    """A zip member's path, or Refusal. Relative, forward-slashed, inside the folder."""
    if not name or name != name.strip() or "\\" in name or name.startswith("/") or ":" in name:
        raise Refusal(f"unsafe file name in package: {scrub(name, 60)}")
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise Refusal(f"unsafe file name in package: {scrub(name, 60)}")
    if name.startswith(NEVER_TOUCH):
        raise Refusal("a package may not contain the interpreter")
    return name


class Updater:
    def __init__(self, *, app_dir, work_dir, data_root, public_key: bytes, channel: str,
                 install_id: str, port: int, http: Callable, ops, clock: Callable = time.time,
                 log: Optional[Callable[[str], None]] = None):
        self.app = Path(app_dir)
        self.work = Path(work_dir)
        self.data_root = Path(data_root)
        self.pub = public_key
        self.channel = channel
        self.install_id = install_id
        self.port = port
        self.http = http
        self.ops = ops
        self.clock = clock
        self._log = log or (lambda m: None)
        self.work.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ state
    def log(self, msg: str) -> None:
        self._log(msg)

    def _state(self) -> dict:
        try:
            return json.loads((self.work / "state.json").read_text(encoding="utf-8"))
        except Exception:                                      # noqa: BLE001
            return {"done": [], "attempts": {}, "deferred": {}, "unreported": []}

    def _save(self, st: dict) -> None:
        st["done"] = st.get("done", [])[-200:]
        st["unreported"] = st.get("unreported", [])[-20:]
        _atomic_write(self.work / "state.json", json.dumps(st).encode("utf-8"))

    def installed(self) -> dict:
        """What the files on disk say they are. (Not what any process claims.)"""
        try:
            m = json.loads((self.app / MANIFEST).read_text(encoding="utf-8"))
            return {"version": str(m.get("app_version") or "0.0.0"),
                    "build_seq": int(m.get("build_seq") or 0),
                    "ui_build": str(m.get("ui_build") or ""),
                    "requirements_sha256": str(m.get("requirements_sha256") or ""),
                    "files": dict(m.get("files") or {})}
        except Exception:                                      # noqa: BLE001
            return {"version": "0.0.0", "build_seq": 0, "ui_build": "",
                    "requirements_sha256": "", "files": {}}

    def status(self, state: str, detail: str = "", **extra) -> None:
        """What the app (and a person at the PC) may read. Never raises."""
        try:
            inst = self.installed()
            st = self._state()
            doc = {"updater_version": UPDATER_VERSION, "state": state, "detail": scrub(detail),
                   "at": int(self.clock()), "installed_version": inst["version"],
                   "installed_build_seq": inst["build_seq"],
                   "last_outcome": st.get("last_outcome", ""), "last_outcome_at": st.get("last_outcome_at", 0),
                   "last_check_at": st.get("last_check_at", 0)}
            doc.update(extra)
            _atomic_write(self.work / "status.json", json.dumps(doc).encode("utf-8"))
        except Exception:                                      # noqa: BLE001
            pass

    # ----------------------------------------------------------------- report
    def _report(self, outcome: str, order: Optional[dict], detail: str = "",
                frm: str = "", to: str = "") -> None:
        st = self._state()
        st["last_outcome"] = outcome
        st["last_outcome_at"] = int(self.clock())
        st.setdefault("unreported", []).append({
            "nonce": (order or {}).get("nonce", ""), "outcome": outcome, "detail": scrub(detail),
            "from_version": frm, "to_version": to, "at": int(self.clock())})
        self._save(st)
        self._flush_reports()

    def _flush_reports(self) -> None:
        st = self._state()
        left = []
        for r in st.get("unreported", []):
            try:
                code, _ = self.http("/v1/update/report", {"install_id": self.install_id, **r})
                if code != 200:
                    left.append(r)
            except Exception:                                  # noqa: BLE001
                left.append(r)
        st["unreported"] = left
        self._save(st)

    # -------------------------------------------------------------------- run
    def run_once(self) -> dict:
        inst = self.installed()
        st = self._state()
        st["last_check_at"] = int(self.clock())
        self._save(st)
        self.status("checking")
        self._flush_reports()
        health = self.ops.app_health(self.port)
        idle = self.ops.app_idle(self.port)
        try:
            code, resp = self.http("/v1/update/check", {
                "install_id": self.install_id, "version": inst["version"],
                "build_seq": inst["build_seq"], "channel": self.channel,
                "updater_version": UPDATER_VERSION,
                "app_running": health is not None, "idle": bool(idle) if idle is not None else None,
                "last_outcome": st.get("last_outcome", "")})
        except Exception as exc:                               # noqa: BLE001
            self.status("offline", f"could not reach the control plane ({exc.__class__.__name__})")
            return {"outcome": "offline"}
        if code != 200 or not isinstance(resp, dict) or not resp.get("ok"):
            self.status("refused", f"the control plane answered {code}")
            return {"outcome": "refused", "code": code}

        orders = self._valid_orders(resp.get("orders") or [], st)
        pick = self._pick(orders)
        if pick is None:
            self.status("up to date" if not orders else "waiting", "nothing to do")
            return {"outcome": "none"}
        order = pick
        releases = resp.get("releases") or {}
        try:
            if order["action"] == "remove":
                return self._do_remove(order)
            return self._do_update(order, releases.get(order.get("version", "")), inst,
                                   repair=order["action"] == "repair")
        except Refusal as r:
            return self._finish_refusal(order, r, inst)
        except Exception as exc:                               # noqa: BLE001
            self.log(f"unexpected failure: {exc!r}")
            r = Refusal(f"unexpected {exc.__class__.__name__}: {exc}", permanent=False)
            return self._finish_refusal(order, r, inst)

    def _finish_refusal(self, order: dict, r: Refusal, inst: dict) -> dict:
        st = self._state()
        n = st.setdefault("attempts", {}).get(order["nonce"], 0) + 1
        st["attempts"][order["nonce"]] = n
        terminal = r.permanent or n >= MAX_ATTEMPTS
        if terminal:
            st.setdefault("done", []).append(order["nonce"])
        self._save(st)
        self._report("refused" if r.permanent else "failed", order,
                     str(r) + ("" if terminal else f" (attempt {n} of {MAX_ATTEMPTS})"),
                     inst["version"], order.get("version", ""))
        self.status("failed" if not r.permanent else "refused", str(r))
        return {"outcome": "refused" if r.permanent else "failed", "detail": str(r)}

    # ----------------------------------------------------------------- orders
    def _valid_orders(self, entries: list, st: dict) -> list:
        out = []
        now = int(self.clock())
        for e in entries[:10]:
            if not isinstance(e, dict):
                continue
            try:
                doc = rf.check_order(self.pub, e.get("order_b64", ""), e.get("sig", ""),
                                     install_id=self.install_id, channel=self.channel, now=now)
            except rf.OrderRefused as exc:
                self.log(f"order ignored: {exc}")
                continue
            if doc["nonce"] in st.get("done", []):
                continue
            if int(doc.get("not_before") or 0) > now:
                continue
            out.append(doc)
        return out

    @staticmethod
    def _pick(orders: list) -> Optional[dict]:
        for action in ("remove", "repair", "update"):
            c = [o for o in orders if o["action"] == action]
            if c:
                if action == "remove":
                    return sorted(c, key=lambda o: o["issued_at"])[-1]
                return sorted(c, key=lambda o: (rf.version_tuple(o["version"]), o["issued_at"]))[-1]
        return None

    # ----------------------------------------------------------------- update
    def _do_update(self, order: dict, rel_entry: Optional[dict], inst: dict, *, repair: bool) -> dict:
        want = order["version"]
        if not isinstance(rel_entry, dict):
            raise Refusal(f"the control plane did not supply release {want}", permanent=False)
        raw = str(rel_entry.get("release_json", "")).encode("utf-8")
        doc = rf.verify_release(self.pub, raw, rel_entry.get("sig", ""))
        if doc is None:
            raise Refusal("the release is not signed by the supplier's key")
        if doc["version"] != want or doc["channel"] != self.channel:
            raise Refusal("the release is not the one the order names")
        same = doc["version"] == inst["version"] and doc["build_seq"] == inst["build_seq"]
        if same and not repair:
            self._mark_done(order)
            self._report("ok", order, "already on this release", inst["version"], want)
            self.status("up to date", "already on this release")
            return {"outcome": "ok", "detail": "already"}
        if doc["build_seq"] < inst["build_seq"] and not order.get("allow_downgrade"):
            raise Refusal("this release is older than the one installed")
        have_req, want_req = inst["requirements_sha256"], doc.get("requirements_sha256", "")
        if have_req and want_req and have_req != want_req:
            self._mark_done(order)
            self._report("needs_full_installer", order,
                         "this release needs different libraries; run the full installer",
                         inst["version"], want)
            self.status("needs full installer", "this release needs different libraries")
            return {"outcome": "needs_full_installer"}

        # wait for a quiet moment (never for a repair of a broken install)
        if not repair or self.ops.app_health(self.port) is not None:
            if self.ops.app_idle(self.port) is False and not self._defer_expired(order):
                self.status("waiting", "people are using ParaIQ; will try again later")
                self._report_once_deferred(order, inst, want)
                return {"outcome": "deferred"}

        self.status("downloading", f"release {want}")
        code, data = self.http("/v1/update/package", {"install_id": self.install_id, "version": want}, raw=True)
        if code != 200 or not isinstance(data, (bytes, bytearray)):
            raise Refusal(f"the package could not be downloaded ({code})", permanent=False)
        if len(data) != doc["zip_size"] or _sha256_bytes(bytes(data)) != doc["zip_sha256"]:
            raise Refusal("the downloaded package does not match its signed description", permanent=False)

        staged = self._unpack(bytes(data), doc)
        self.status("checking the new files", f"release {want}")
        ok, detail = self.ops.smoke(staged, self.app)
        if not ok:
            shutil.rmtree(staged, ignore_errors=True)
            raise Refusal(f"the new files did not start in a trial: {detail}")

        return self._swap(order, doc, staged, inst, repair)

    def _defer_expired(self, order: dict) -> bool:
        st = self._state()
        first = st.setdefault("deferred", {}).setdefault(order["nonce"], int(self.clock()))
        self._save(st)
        return int(self.clock()) - first > MAX_DEFER_HOURS * 3600

    def _report_once_deferred(self, order: dict, inst: dict, want: str) -> None:
        st = self._state()
        key = "d:" + order["nonce"]
        if key in st.get("done", []):
            return
        st.setdefault("done", []).append(key)
        self._save(st)
        self._report("deferred", order, "people were using ParaIQ", inst["version"], want)

    def _mark_done(self, order: dict) -> None:
        st = self._state()
        st.setdefault("done", []).append(order["nonce"])
        self._save(st)

    def _unpack(self, data: bytes, doc: dict) -> Path:
        staged = self.work / "staged" / str(doc["build_seq"])
        shutil.rmtree(self.work / "staged", ignore_errors=True)
        staged.mkdir(parents=True)
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise Refusal("the package is not a zip file") from exc
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise Refusal("the package is implausibly large")
        listed = dict(doc["files"])
        seen = set()
        for info in infos:
            name = safe_member(info.filename)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise Refusal("the package contains a link")
            if name in seen:
                raise Refusal("the package lists a file twice")
            seen.add(name)
            if name not in listed:
                raise Refusal(f"the package holds a file the signed list does not: {scrub(name, 60)}")
            body = z.read(info)
            if _sha256_bytes(body) != listed[name]:
                raise Refusal(f"a file in the package differs from its signed hash: {scrub(name, 60)}")
            target = staged / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        missing = set(listed) - seen
        if missing:
            raise Refusal(f"the package lacks {len(missing)} signed files")
        for rel in listed:
            safe_member(rel)
        return staged

    def _swap(self, order: dict, doc: dict, staged: Path, inst: dict, repair: bool) -> dict:
        new_files = dict(doc["files"])
        old_files = set(inst["files"]) | {MANIFEST}
        touched = sorted(f for f in (old_files | set(new_files)) if not f.startswith(NEVER_TOUCH))
        backup = self.work / "backup" / f"{inst['version']}-{inst['build_seq']}"
        shutil.rmtree(backup, ignore_errors=True)
        created = []
        self.status("updating", f"to {doc['version']}")
        self.ops.stop_app(self.app)
        try:
            # 1. back up everything we may change or delete
            for rel in touched:
                src = self.app / rel
                if src.is_file():
                    dst = backup / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                else:
                    created.append(rel)
            # 2. write new files (manifest last, so a crash leaves an honest mismatch)
            order_of = sorted(new_files, key=lambda r: (r == MANIFEST, r))
            for rel in order_of:
                dest = self.app / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".paraiq-new")
                shutil.copyfile(staged / rel, tmp)
                os.replace(tmp, dest)
            # 3. remove files the old release had and the new one does not
            for rel in sorted(old_files - set(new_files)):
                if rel.startswith(NEVER_TOUCH):
                    continue
                p = self.app / rel
                if p.is_file():
                    p.unlink()
            # 4. the disk must now say exactly what the signed release says
            bad = [rel for rel, h in new_files.items()
                   if not (self.app / rel).is_file() or _sha256_file(self.app / rel) != h]
            if bad:
                raise RuntimeError(f"{len(bad)} files do not match after copying")
            # 5. start, and insist the NEW version is what answers
            self.status("starting", f"release {doc['version']}")
            started = self.ops.start_app(self.app)
            if started:
                healthy, why = self._wait_healthy(doc["version"])
                if not healthy:
                    raise RuntimeError(f"the new version did not come up ({why})")
        except Exception as exc:                               # noqa: BLE001
            return self._rollback(order, inst, doc, backup, created, touched, exc)

        self._mark_done(order)
        shutil.rmtree(self.work / "staged", ignore_errors=True)
        self._prune_backups()
        detail = f"{inst['version']} -> {doc['version']}" + ("" if started else
                  "; installed and verified, app not started (nobody signed in at the PC)")
        self._report("ok" if started else "ok_not_started", order, detail, inst["version"], doc["version"])
        self.status("up to date", detail)
        return {"outcome": "ok" if started else "ok_not_started", "detail": detail}

    def _wait_healthy(self, want_version: str) -> tuple[bool, str]:
        deadline = self.clock() + HEALTH_WAIT_SECONDS
        last = "no answer"
        while True:
            h = self.ops.app_health(self.port)
            if h is not None:
                v = h.get("version") if isinstance(h, dict) else None
                if v in (None, want_version):
                    return True, "ok"
                last = f"still reporting version {v}"
            if self.clock() >= deadline:
                return False, last
            self.ops.sleep(2)

    def _rollback(self, order, inst, doc, backup: Path, created: list, touched: list, exc) -> dict:
        self.log(f"rolling back: {exc!r}")
        self.status("rolling back", str(exc))
        problems = 0
        try:
            self.ops.stop_app(self.app)
        except Exception:                                      # noqa: BLE001
            pass
        for rel in touched:
            try:
                src = backup / rel
                dest = self.app / rel
                if src.is_file():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    tmp = dest.with_name(dest.name + ".paraiq-old")
                    shutil.copyfile(src, tmp)
                    os.replace(tmp, dest)
                elif rel in created and dest.is_file():
                    dest.unlink()
            except Exception:                                  # noqa: BLE001
                problems += 1
        try:
            self.ops.start_app(self.app)
        except Exception:                                      # noqa: BLE001
            pass
        clean = problems == 0 and self.installed()["version"] == inst["version"]
        outcome = "rolled_back" if clean else "failed_dirty"
        st = self._state()
        st.setdefault("attempts", {})[order["nonce"]] = st.get("attempts", {}).get(order["nonce"], 0) + 1
        if st["attempts"][order["nonce"]] >= MAX_ATTEMPTS or outcome == "failed_dirty":
            st.setdefault("done", []).append(order["nonce"])
        self._save(st)
        self._report(outcome, order, f"{exc.__class__.__name__}: {exc}", inst["version"], doc["version"])
        self.status(outcome.replace("_", " "), str(exc))
        return {"outcome": outcome, "detail": str(exc)}

    def _prune_backups(self) -> None:
        root = self.work / "backup"
        if not root.is_dir():
            return
        kept = sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in kept[KEEP_BACKUPS:]:
            shutil.rmtree(p, ignore_errors=True)

    # ----------------------------------------------------------------- remove
    def assert_removable(self) -> None:
        """The checks that stand between a signed order and the program folder."""
        app = self.app.resolve()
        data = self.data_root.resolve()
        if not ((app / MANIFEST).is_file() or (app / "backend" / "channel.json").is_file()):
            raise Refusal("this folder does not look like a ParaIQ install; nothing was removed")
        if len(app.parts) < 3:
            raise Refusal("the program folder is too close to the top of the disk; nothing was removed")
        if data == app or app in data.parents or data in app.parents:
            raise Refusal("the data folder and the program folder overlap; nothing was removed")

    def _do_remove(self, order: dict) -> dict:
        inst = self.installed()
        self.assert_removable()
        self._mark_done(order)
        self._report("removing", order, "program removal started; the data folder is kept",
                     inst["version"], "")
        self.status("removing", "program removal started")
        self._write_note()
        self.ops.stop_app(self.app)
        launched = False
        try:
            launched = bool(self.ops.spawn_uninstall(self.app, self.work))
        except Exception as exc:                               # noqa: BLE001
            self.log(f"uninstaller not launched: {exc!r}")
        if not launched:
            self._remove_manually()
        self.status("removed", "program removed; the data folder was kept")
        return {"outcome": "removed", "via": "uninstaller" if launched else "manual"}

    def _write_note(self) -> None:
        try:
            self.data_root.mkdir(parents=True, exist_ok=True)
            (self.data_root / NOTE_NAME).write_text(
                "ParaIQ licence ended\r\n\r\n"
                "The ParaIQ program has been removed from this computer by its supplier because the "
                "licence has ended.\r\n\r\n"
                "THIS FOLDER IS YOUR OWN INFORMATION and has not been touched: your clients, cases, "
                "documents and settings are all still here. Please keep it.\r\n\r\n"
                "To get access to it again, or to discuss the licence, contact the supplier named in "
                "the ParaIQ Copyright and Privacy Policy.\r\n", encoding="utf-8")
        except Exception:                                      # noqa: BLE001
            pass

    def _remove_manually(self) -> None:
        """No uninstaller to call. Delete the program folder - which assert_removable
        has proved does not contain, or sit inside, the data folder."""
        self.assert_removable()
        shutil.rmtree(self.app, ignore_errors=True)
        try:
            self.ops.spawn_delayed_rmdir(self.app)
        except Exception:                                      # noqa: BLE001
            pass
