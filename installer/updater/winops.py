"""
The parts of the updater that touch Windows. Everything here is replaced by a fake
in the tests, so THIS FILE IS THE PART THAT HAS ONLY EVER BEEN RUN ON A REAL PC -
and, until the first real run, not even that. It is kept small and every function
is best-effort: a failure here becomes a clear outcome in the admin panel (e.g.
"installed and verified, app not started"), never a crash.

  stop_app        end THIS install's pythonw.exe (by full path, so the live and
                  demo apps on one PC never stop each other)
  start_app       start the launcher in the signed-in person's own session, with
                  their rights. A service in session 0 cannot show a tray icon or
                  drive Word, so it starts the app as the console user instead
  spawn_uninstall run the program's own uninstaller after this process has exited
  harden_dir      make the work folder writable only by SYSTEM and administrators
"""
from __future__ import annotations

import json
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def _ps(command: str, timeout: int = 60) -> int:
    if not IS_WINDOWS:
        return 1
    try:
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            timeout=timeout, creationflags=CREATE_NO_WINDOW, capture_output=True).returncode
    except Exception:                                          # noqa: BLE001
        return 1


# --------------------------------------------------------------------------- #
# Talking to the control plane
# --------------------------------------------------------------------------- #

def make_http(base_url: str, key: str):
    base = base_url.rstrip("/")
    ctx = ssl.create_default_context()

    def http(path: str, body: dict, raw: bool = False, timeout: int = 90):
        req = urllib.request.Request(
            base + path, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                     "User-Agent": "paraiq-updater/1"})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                status, data = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, data = e.code, e.read()
        if raw and status == 200:
            return status, data
        try:
            return status, json.loads(data.decode("utf-8"))
        except Exception:                                      # noqa: BLE001
            return status, {}
    return http


# --------------------------------------------------------------------------- #
# The running app, as seen from outside it
# --------------------------------------------------------------------------- #

def _local_json(port: int, path: str, timeout: float = 4.0):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:                                          # noqa: BLE001
        return None


class RealOps:
    def __init__(self, port: int):
        self.port = port

    def sleep(self, s: float) -> None:
        time.sleep(s)

    def app_health(self, port: int):
        return _local_json(port, "/health")

    def app_idle(self, port: int):
        d = _local_json(port, "/health/idle")
        if not isinstance(d, dict) or "idle" not in d:
            return None
        return bool(d["idle"])

    def smoke(self, staged: Path, app_dir: Path):
        """Can the new code at least be imported, with the installed libraries?"""
        py = Path(app_dir) / "python" / ("python.exe" if IS_WINDOWS else "bin/python3")
        if not py.is_file():
            py = Path(sys.executable)
        import tempfile
        tmp = tempfile.mkdtemp(prefix="paraiq-smoke-")
        env = dict(os.environ)
        for k in [k for k in env if k.startswith("PP_")]:
            env.pop(k)
        env.update({"PP_DATA_ROOT": tmp, "PYTHONDONTWRITEBYTECODE": "1"})
        try:
            r = subprocess.run([str(py), "-c", "import app.main"], cwd=str(staged / "backend"),
                               env=env, capture_output=True, text=True, timeout=120,
                               creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0)
        except Exception as exc:                               # noqa: BLE001
            return False, f"trial run failed ({exc.__class__.__name__})"
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
        if r.returncode != 0:
            tail = (r.stderr or "").strip().splitlines()[-1:] or ["no message"]
            return False, tail[0]
        return True, "ok"

    def stop_app(self, app_dir: Path) -> None:
        exe = str(Path(app_dir) / "python" / "pythonw.exe")
        _ps("Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -eq '"
            + exe.replace("'", "''") + "' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; "
            "Wait-Process -Id $_.ProcessId -Timeout 15 -ErrorAction SilentlyContinue }", timeout=90)

    def start_app(self, app_dir: Path) -> bool:
        return start_in_console_session(app_dir)

    def spawn_uninstall(self, app_dir: Path, work_dir: Path) -> bool:
        if not IS_WINDOWS:
            return False
        unins = None
        for cand in sorted(Path(app_dir).glob("unins*.exe")):
            unins = cand
            break
        if unins is None:
            return False
        # Wait a few seconds so this process has exited and released python\,
        # then the program's own uninstaller (it keeps the data folder), then sweep
        # whatever it could not delete. All one detached shell command.
        chain = (f'ping -n 6 127.0.0.1 >nul & "{unins}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
                 f' & rmdir /s /q "{app_dir}"')
        subprocess.Popen(["cmd.exe", "/c", chain], creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
                         close_fds=True)
        return True

    def spawn_delayed_rmdir(self, path: Path) -> None:
        if IS_WINDOWS:
            subprocess.Popen(["cmd.exe", "/c", f'ping -n 6 127.0.0.1 >nul & rmdir /s /q "{path}"'],
                             creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, close_fds=True)


def is_admin() -> bool:
    """Is this process allowed to change what only administrators may change?

    SYSTEM (the scheduled task) counts: its token carries the Administrators
    group. FAILS OPEN - if Windows cannot be asked, say yes and let the service
    try, so a service that would have worked is never refused over a question it
    could not answer. The cost of a wrong yes is the old behaviour (a permission
    error in the log); the cost of a wrong no would be an update that never runs.
    """
    try:
        if IS_WINDOWS:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        geteuid = getattr(os, "geteuid", None)
        return geteuid() == 0 if geteuid else True
    except Exception:                                          # noqa: BLE001
        return True


def harden_dir(path: Path) -> None:
    """Only SYSTEM and administrators may change what is in the work folder; ordinary
    users may read it (the app shows the updater's status). Stops a local user planting
    a link where SYSTEM is about to write."""
    if not IS_WINDOWS:
        return
    try:
        subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r",
                        "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", "*S-1-5-32-545:(OI)(CI)RX"],
                       capture_output=True, timeout=30, creationflags=CREATE_NO_WINDOW)
    except Exception:                                          # noqa: BLE001
        pass


def start_in_console_session(app_dir: Path) -> bool:
    """Start launcher.pyw as the person at the keyboard, in their session.

    WTSQueryUserToken + CreateProcessAsUser, which only SYSTEM may call. Returns
    False (never raises) if nobody is signed in or anything refuses - the update is
    still good, and the app starts when the next person opens it.
    """
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        ue = ctypes.WinDLL("userenv", use_last_error=True)
        k32.WTSGetActiveConsoleSessionId.restype = wintypes.DWORD

        class STARTUPINFO(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
                        ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                        ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
                        ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
                        ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
                        ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
                        ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]

        class PROCESS_INFORMATION(ctypes.Structure):
            _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                        ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]

        session = k32.WTSGetActiveConsoleSessionId()
        if session == 0xFFFFFFFF:
            return False
        token = wintypes.HANDLE()
        if not wts.WTSQueryUserToken(session, ctypes.byref(token)):
            return False
        env = ctypes.c_void_p()
        if not ue.CreateEnvironmentBlock(ctypes.byref(env), token, False):
            env = ctypes.c_void_p()
        si = STARTUPINFO()
        si.cb = ctypes.sizeof(si)
        si.lpDesktop = "winsta0\\default"
        pi = PROCESS_INFORMATION()
        app = Path(app_dir)
        cmd = ctypes.create_unicode_buffer(f'"{app / "python" / "pythonw.exe"}" "{app / "launcher.pyw"}" --background')
        flags = 0x00000400 | DETACHED_PROCESS          # CREATE_UNICODE_ENVIRONMENT
        ok = adv.CreateProcessAsUserW(token, None, cmd, None, None, False, flags, env, str(app),
                                      ctypes.byref(si), ctypes.byref(pi))
        if ok:
            k32.CloseHandle(pi.hProcess)
            k32.CloseHandle(pi.hThread)
        if env:
            ue.DestroyEnvironmentBlock(env)
        k32.CloseHandle(token)
        return bool(ok)
    except Exception:                                          # noqa: BLE001
        return False


# --------------------------------------------------------------------------- #
# The scheduled task that runs the updater
# --------------------------------------------------------------------------- #

def task_xml(app_dir, task_description: str = "ParaIQ updater") -> str:
    """The Task Scheduler definition. Made here, not typed into the installer, so it
    can be tested: a wrong flag in it is the difference between an updater that runs
    on every laptop and one that never runs on a laptop on battery.

    * SYSTEM, highest privileges: the program lives in Program Files.
    * at start-up (after a short delay) and every 4 hours;
    * NOT "only on AC power": a fee earner's laptop is on battery most of the day;
    * StartWhenAvailable: a PC that was off at the scheduled time runs it on waking;
    * RunOnlyIfNetworkAvailable: no point asking a Worker it cannot reach;
    * a 30 minute limit, and never two at once.
    """
    from xml.sax.saxutils import escape
    app = Path(app_dir)
    exe = escape(str(app / "python" / "pythonw.exe"))
    script = escape(str(app / "updater" / "updater.py"))
    work = escape(str(app / "updater"))
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{escape(task_description)}</Description>
  </RegistrationInfo>
  <Triggers>
    <BootTrigger>
      <Enabled>true</Enabled>
      <Delay>PT3M</Delay>
    </BootTrigger>
    <TimeTrigger>
      <Enabled>true</Enabled>
      <StartBoundary>2026-01-01T00:07:00</StartBoundary>
      <Repetition>
        <Interval>PT4H</Interval>
      </Repetition>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{exe}</Command>
      <Arguments>"{script}"</Arguments>
      <WorkingDirectory>{work}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def register_task(app_dir, task_name: str, runner=None) -> tuple:
    """Create (or replace) the scheduled task. Returns (ok, message)."""
    import tempfile
    runner = runner or (lambda args: subprocess.run(args, capture_output=True, text=True, timeout=60,
                                                    creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0))
    fd, tmp = tempfile.mkstemp(suffix=".xml", prefix="paraiq-task-")
    os.close(fd)
    try:
        Path(tmp).write_text(task_xml(app_dir, task_name), encoding="utf-16")     # Task Scheduler wants UTF-16
        r = runner(["schtasks", "/Create", "/TN", task_name, "/XML", tmp, "/F"])
        ok = getattr(r, "returncode", 1) == 0
        return ok, (getattr(r, "stdout", "") or getattr(r, "stderr", "") or "").strip()[:200]
    except Exception as exc:                                   # noqa: BLE001
        return False, f"{exc.__class__.__name__}: {exc}"[:200]
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def delete_task(task_name: str, runner=None) -> tuple:
    runner = runner or (lambda args: subprocess.run(args, capture_output=True, text=True, timeout=60,
                                                    creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0))
    try:
        r = runner(["schtasks", "/Delete", "/TN", task_name, "/F"])
        return getattr(r, "returncode", 1) == 0, (getattr(r, "stdout", "") or getattr(r, "stderr", "") or "").strip()[:200]
    except Exception as exc:                                   # noqa: BLE001
        return False, f"{exc.__class__.__name__}: {exc}"[:200]
