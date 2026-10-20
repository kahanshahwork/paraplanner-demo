"""
Office session shutdown.

Run:  python tests/office_shutdown_test.py       (works on any OS — Office is faked)

WHAT BROKE. OfficeConverter.close() quits Word and force-kills only the pids it
started. It was correct, and nothing called it: the teardown sat in the COM
thread's `finally`, that thread is a daemon, and a daemon's `finally` does not
run at process exit. Every stop leaked a Word process. Four were found alive on
one machine, the oldest nine hours old — and an orphan sitting on a modal export
dialog is what turns a working converter into "RPC server is unavailable" on the
next run.

Office is stubbed here rather than driven, deliberately: this tests the SHUTDOWN
PATH, and the conversion behaviour must not be touched by it.
"""
import os
import sys
import tempfile
import threading
import time

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="ppoffice-")

# pythoncom, win32com and psutil are Windows-only, and the modules under test
# import them at module scope. Stubbed so the SHUTDOWN LOGIC can be exercised
# anywhere — none of the conversion behaviour is touched or tested here, and on
# Windows the real modules are imported instead of these.
import types                                          # noqa: E402
for name in ("pythoncom", "win32com", "win32com.client", "psutil"):
    if name not in sys.modules:
        try:
            __import__(name)
        except ImportError:
            mod = types.ModuleType(name)
            if name == "pythoncom":
                mod.CoInitialize = lambda: None
                mod.CoUninitialize = lambda: None
            if name == "psutil":
                class _NoProc(Exception): pass
                mod.Process = lambda pid: (_ for _ in ()).throw(_NoProc())
                mod.NoSuchProcess = _NoProc
                mod.AccessDenied = _NoProc
                mod.TimeoutExpired = _NoProc
                mod.process_iter = lambda *a, **k: []
            sys.modules[name] = mod
if "win32com" in sys.modules and not hasattr(sys.modules["win32com"], "client"):
    sys.modules["win32com"].client = sys.modules.get("win32com.client")

import _paths  # noqa: F401,E402  (puts backend/ on sys.path)
from app.services import office_bridge                # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name +
          (f"  — {detail}" if detail and not cond else ""))


class FakeConverter:
    """Stands in for a live Word/Excel session."""
    def __init__(self):
        self.closed = False
        self.closed_on = None
        self._word_pids = {4242}
        self._excel_pids = set()

    def close(self):
        self.closed = True
        self.closed_on = threading.current_thread().name


print("\n-- a stopped session quits Office -----------------------------")
w = office_bridge._worker
w._ensure_thread()
fake = FakeConverter()
w._converter = fake
time.sleep(0.3)
check("the COM thread is running", w._thread.is_alive())

office_bridge.shutdown(timeout=10)
check("Office was quit", fake.closed is True,
      "this is the leak — every stop left a Word process behind")
# Office objects belong to the apartment that created them. Closing from the
# caller's thread would be the obvious thing to write, and undefined behaviour.
check("it was quit ON the COM thread", fake.closed_on == "office-com",
      f"closed on {fake.closed_on}")
check("the thread has stopped", not w._thread.is_alive())

print("\n-- shutdown is safe to call when nothing is running ----------")
try:
    office_bridge.shutdown(timeout=5)
    office_bridge.shutdown(timeout=5)
    check("calling it twice does not raise", True)
except Exception as exc:                             # noqa: BLE001
    check("calling it twice does not raise", False, str(exc))

print("\n-- a wedged COM thread still releases the processes ----------")
# A conversion stuck inside a COM call cannot be interrupted. The apartment
# cannot be unwound, but the pids can still be ended — and only ours.
killed = []
import app.services.office_converter as oc
real_kill = getattr(oc, "_kill_pids", None)
oc._kill_pids = lambda pids: killed.extend(sorted(pids))

w2 = office_bridge._ComWorker()
office_bridge._worker = w2
stuck = threading.Event()


def wedged():
    stuck.wait(30)                                   # never finishes in time


w2._ensure_thread()
w2._q.put(office_bridge._Job(fn=wedged, done=threading.Event()))
time.sleep(0.3)
w2._converter = FakeConverter()
office_bridge.shutdown(timeout=1.5)                  # will not join in time
check("the pids we started are killed as a last resort", killed == [4242],
      f"killed={killed}")
stuck.set()
if real_kill:
    oc._kill_pids = real_kill

print("\n-- only our own processes are ever targeted ------------------")
import inspect
src = inspect.getsource(oc._kill_pids) if real_kill else ""
check("the killer works from a pid set, never a process name",
      "psutil.Process(pid)" in src and "WINWORD" not in src,
      "a name-based kill would close a Word the user has open")

print("\n-- the app registers the hook -------------------------------")
main_src = open("app/main.py", encoding="utf-8").read()
check("a FastAPI shutdown hook calls it",
      '@app.on_event("shutdown")' in main_src and "office_bridge.shutdown()" in main_src)
check("atexit covers exits FastAPI never sees",
      "_atexit.register(_close_office)" in main_src)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
