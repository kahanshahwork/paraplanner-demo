#!/usr/bin/env python3
"""When Word says "Call was rejected", the document is not the problem.

    python tests/word_recovery_test.py

WHAT BROKE. A batch of client documents was prepared and the first Word failure
("file in use") was followed by EVERY later Word document failing with
"Call was rejected by callee (-2147418111)". The documents were ordinary; the one
Word instance kept for the batch had got into a state where it refused calls, and
nothing ever replaced it.

WHAT THIS PINS, with a stand-in for Word (no Office, runs anywhere):
  * a busy refusal is retried and the document converts, on the SAME instance;
  * a dead instance is replaced — and only the instance this app started: a
    person's own Word, running beside it, is never touched;
  * a poisoned instance (refuses everything) costs one document one recovery,
    not the rest of the batch;
  * a document Word will not let go of gets its instance replaced before the next
    document, instead of failing the next one;
  * a temp-folder lock left by Office does not fail a document whose PDF was made;
  * a genuine document problem (password, corrupt) is NOT retried — trying again
    would only repeat or hide the refusal;
  * recovery is bounded: an instance that never recovers fails the document after
    ONE replacement, not forever.

SHUTDOWN: a refused Quit is retried while Word is busy, is not a warning when Word is
already gone, and when it is a warning it carries Word's error number; the process id
is ended whichever way it went.

MUTATION CHECK: delete the `self._recycle(kind)` call in convert() -> the
poisoned-instance and dead-instance checks fail; make `classify` return None for
busy -> the retry checks fail; replace `_rmtree_quiet(tmp)` with `shutil.rmtree(tmp)`
-> the temp-lock check fails.
"""
import os
import sys
import tempfile
import types

import _paths  # noqa: F401

PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}" + (f"\n         {note}" if note else ""))


# ----------------------------------------------------------- Office stand-ins --
RUNNING = {5555: "WINWORD.EXE"}          # 5555 is the PERSON'S OWN Word
CREATED = []                              # every instance this app started
KILLED = []


class NoSuchProcess(Exception):
    pass


psutil = types.ModuleType("psutil")
psutil.NoSuchProcess = NoSuchProcess
psutil.AccessDenied = type("AccessDenied", (Exception,), {})
psutil.TimeoutExpired = type("TimeoutExpired", (Exception,), {})


def process_iter(attrs=None):
    for pid, name in list(RUNNING.items()):
        yield types.SimpleNamespace(info={"pid": pid, "name": name})


class Process:
    def __init__(self, pid):
        if pid not in RUNNING:
            raise NoSuchProcess()
        self.pid = pid

    def kill(self):
        KILLED.append(self.pid)
        RUNNING.pop(self.pid, None)

    def wait(self, timeout=None):
        pass

    def name(self):
        return "WINWORD.EXE"


psutil.process_iter = process_iter
psutil.Process = Process
sys.modules["psutil"] = psutil

pythoncom = types.ModuleType("pythoncom")
pythoncom.CoInitialize = lambda *a, **k: None
pythoncom.CoUninitialize = lambda *a, **k: None
sys.modules["pythoncom"] = pythoncom


class ComError(Exception):
    """Shaped like pywintypes.com_error: (hresult, text, excepinfo, argerr)."""

    def __init__(self, code, text="COM error"):
        super().__init__(code, text, None, None)
        self.hresult = code


BUSY = -2147418111
DEAD = -2147023174
behaviour = {"open": lambda w, p: None, "export": lambda w, p: None, "close": lambda w, d: None}


class Doc:
    def __init__(self, word, path):
        self.word, self.path = word, path

    def ExportAsFixedFormat(self, OutputFileName=None, **kw):
        exc = behaviour["export"](self.word, self.path)
        if exc:
            raise exc
        with open(OutputFileName, "wb") as f:
            f.write(b"%PDF-1.4 stand-in")

    def Close(self, SaveChanges=0):
        exc = behaviour["close"](self.word, self)
        if exc:
            raise exc


class Documents:
    def __init__(self, word):
        self.word = word

    def Open(self, FileName=None, **kw):
        exc = behaviour["open"](self.word, FileName)
        if exc:
            raise exc
        return Doc(self.word, FileName)


class Word:
    def __init__(self, n):
        self.n = n
        self.pid = 1000 + n
        self.Documents = Documents(self)
        self.Options = types.SimpleNamespace()
        self.quit = False

    def Quit(self):
        self.quit = True


def DispatchEx(prog_id):
    w = Word(len(CREATED))
    CREATED.append(w)
    RUNNING[w.pid] = "WINWORD.EXE"
    return w


win32com = types.ModuleType("win32com")
client = types.ModuleType("win32com.client")
client.DispatchEx = DispatchEx
client.Dispatch = DispatchEx
win32com.client = client
sys.modules["win32com"] = win32com
sys.modules["win32com.client"] = client

from app.services import office_retry                    # noqa: E402
from app.services import office_converter as oc          # noqa: E402

SLEEPS = []
office_retry.call_with_retry.__kwdefaults__["sleep"] = SLEEPS.append   # no real waiting
oc.time.sleep = lambda s: None

# ---------------------------------------------------------------- the rules ---
print("\n-- telling busy from broken ----------------------------------")
check("Word refusing a call is 'busy'", office_retry.classify(ComError(BUSY)), "busy")
check("…even when only the message survived (wrapped into a failure string)",
      office_retry.classify(oc.ConversionError(
          "in.doc: Word export failed — (-2147418111, 'Call was rejected by callee.', None, None)")), "busy")
check("'RPC server is unavailable' is a dead instance", office_retry.classify(ComError(DEAD)), "dead")
check("…and so is a message-only one",
      office_retry.classify(RuntimeError("The RPC server is unavailable.")), "dead")
check("a password or corrupt-file refusal is neither",
      office_retry.classify(ComError(-2146823114, "password")), None)
check("a file-in-use error is neither", office_retry.classify(PermissionError(32, "in use")), None)

print("\n-- retrying a busy call --------------------------------------")
calls = {"n": 0}


def flaky(fail_times, exc):
    def f():
        calls["n"] += 1
        if calls["n"] <= fail_times:
            raise exc
        return "done"
    return f


calls["n"] = 0; SLEEPS.clear()
check("busy twice then fine -> succeeds", office_retry.call_with_retry(flaky(2, ComError(BUSY))), "done")
check("with growing pauses", SLEEPS, [0.5, 1.0])
calls["n"] = 0; SLEEPS.clear()
try:
    office_retry.call_with_retry(flaky(99, ComError(BUSY)))
    got = "returned"
except ComError:
    got = "raised"
check("busy forever -> gives up and raises", (got, calls["n"]), ("raised", 5))
calls["n"] = 0; SLEEPS.clear()
try:
    office_retry.call_with_retry(flaky(99, ComError(DEAD)))
except ComError:
    pass
check("a dead instance is not waited on", (calls["n"], SLEEPS), (1, []))
calls["n"] = 0
try:
    office_retry.call_with_retry(flaky(99, ComError(-2146823114, "password")))
except ComError:
    pass
check("a real document problem is not retried", calls["n"], 1)

# ------------------------------------------------------------- the converter ---
tmp = tempfile.mkdtemp(prefix="wordrec-")


def make_src(name):
    p = os.path.join(tmp, name)
    with open(p, "wb") as f:
        f.write(b"stand-in document " + name.encode())
    return p


def fresh():
    CREATED.clear(); KILLED.clear(); SLEEPS.clear()
    for pid in [p for p in RUNNING if p != 5555]:
        RUNNING.pop(pid)
    behaviour.update(open=lambda w, p: None, export=lambda w, p: None, close=lambda w, d: None)
    return oc.OfficeConverter()


def convert(conv, name):
    dst = os.path.join(tmp, "out-" + name + ".pdf")
    try:
        conv.convert(make_src(name), dst)
        return "ok" if os.path.getsize(dst) > 0 else "empty"
    except oc.ConversionError as exc:
        return "failed: " + str(exc)[:90]


print("\n-- a busy Word, converted on the same instance ----------------")
conv = fresh()
n = {"c": 0}


def busy_twice(w, p):
    n["c"] += 1
    return ComError(BUSY, "Call was rejected by callee.") if n["c"] <= 2 else None


behaviour["open"] = busy_twice
check("busy on open twice -> the document converts", convert(conv, "busy.docx"), "ok")
check("on ONE instance — nothing was thrown away", (len(CREATED), KILLED), (1, []))

print("\n-- a dead instance is replaced, and only ours ------------------")
conv = fresh()
n = {"c": 0}


def dead_first(w, p):
    n["c"] += 1
    return ComError(DEAD, "The RPC server is unavailable.") if w.n == 0 else None


behaviour["open"] = dead_first
check("dead instance -> the document still converts", convert(conv, "dead.docx"), "ok")
check("a fresh instance was started", len(CREATED), 2)
check("the dead one was ended by its pid", KILLED, [CREATED[0].pid])
check("the person's own Word (pid 5555) was never touched", 5555 in RUNNING and 5555 not in KILLED, True)

print("\n-- one poisoned instance does not sink the batch ---------------")
conv = fresh()
behaviour["open"] = lambda w, p: ComError(BUSY, "Call was rejected by callee.") if w.n == 0 else None
check("the first document recovers", convert(conv, "p1.docx"), "ok")
check("the second needs no recovery", convert(conv, "p2.docx"), "ok")
check("the third neither", convert(conv, "p3.docx"), "ok")
check("one replacement in total, not one per document", len(CREATED), 2)

print("\n-- a document Word will not let go of ---------------------------")
conv = fresh()
behaviour["close"] = lambda w, d: ComError(DEAD, "The RPC server is unavailable.") if w.n == 0 else None
check("the document itself still converts", convert(conv, "stuck.docx"), "ok")
check("the next one runs on a replaced instance", (convert(conv, "after.docx"), len(CREATED)), ("ok", 2))

print("\n-- a leftover temp-folder lock does not fail the document -------")
conv = fresh()
import shutil as _sh                                     # noqa: E402
real_rmtree = _sh.rmtree
locks = {"n": 0}


def locked_rmtree(path, *a, **k):
    if "pdfx_" in str(path) and locks["n"] < 3 and not k.get("ignore_errors"):
        locks["n"] += 1
        raise PermissionError(32, "The process cannot access the file because it is being used by another process")
    return real_rmtree(path, *a, **k)


_sh.rmtree = locked_rmtree
try:
    got = convert(conv, "locked.docx")
finally:
    _sh.rmtree = real_rmtree
check("the PDF was made, so the document is fine", got, "ok")
check("the lock was met and survived", locks["n"] >= 1, True)

print("\n-- a real document problem is not retried ------------------------")
conv = fresh()
n = {"c": 0}


def password(w, p):
    n["c"] += 1
    return ComError(-2146823114, "The password is incorrect.")


behaviour["open"] = password
got = convert(conv, "locked-by-password.docx")
check("it fails, with Word's own reason", got.startswith("failed") and "password" in got, True, got)
check("once: no retry, no replacement", (n["c"], len(CREATED)), (1, 1))

print("\n-- recovery is bounded --------------------------------------------")
conv = fresh()
behaviour["open"] = lambda w, p: ComError(BUSY, "Call was rejected by callee.")
got = convert(conv, "hopeless.docx")
check("an instance that never recovers fails the document", got.startswith("failed"), True, got)
check("after exactly one replacement", len(CREATED), 2)


print("\n-- shutting down: a refused Quit is explained, retried, and never leaves Word --")
import logging as _lg                                       # noqa: E402


class _Cap(_lg.Handler):
    def __init__(self):
        super().__init__()
        self.rows = []

    def emit(self, rec):
        self.rows.append((rec.levelname, rec.getMessage()))


cap = _Cap()
oc.log.addHandler(cap)
oc.log.setLevel(_lg.DEBUG)


def close_with(quit_exc_factory):
    conv = fresh()
    check("(set-up) a document converts so there is a Word to close", convert(conv, "x.docx"), "ok")
    word = CREATED[0]
    calls = {"n": 0}

    def _quit():
        calls["n"] += 1
        exc = quit_exc_factory(calls["n"])
        if exc:
            raise exc
        word.quit = True
    word.Quit = _quit
    cap.rows.clear()
    conv.close()
    return word, calls["n"], list(cap.rows)


word, n, rows = close_with(lambda k: ComError(BUSY, "Call was rejected by callee.") if k <= 2 else None)
check("a busy Word is asked again and quits", (word.quit, n), (True, 3))
check("…with nothing alarming in the log", [r for r in rows if r[0] == "WARNING"], [])

word, n, rows = close_with(lambda k: ComError(DEAD, "The RPC server is unavailable."))
check("a Word that is already gone is not a warning", [r for r in rows if r[0] == "WARNING"], [])
check("…it is noted, with the reason", any("already gone" in r[1] and str(DEAD) in r[1] for r in rows), True)
check("and its process id is still ended", KILLED, [word.pid])

class _NameOnly(Exception):
    """What the real log showed: the exception prints as just the call's name, and
    Word's reason is only on the .hresult attribute."""
    hresult = -2147352567

    def __str__(self):
        return "Word.Application.Quit"


word, n, rows = close_with(lambda k: _NameOnly())
warn = [r for r in rows if r[0] == "WARNING"]
check("an unexplained refusal is ONE warning", len(warn), 1)
check("it carries Word's error number, not just the call's name", "-2147352567" in warn[0][1], True)
check("and says the process is ended by id instead", "process id" in warn[0][1], True)
check("the process id was ended, and only ours (the person's own Word is untouched)",
      (KILLED, 5555 in RUNNING), ([word.pid], True))

print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
