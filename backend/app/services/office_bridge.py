"""
Office -> PDF, driven by the Word / Excel / PowerPoint installed on this machine.

WHY COM AND NOT LIBREOFFICE
LibreOffice re-implements the OOXML spec: it reads the file and re-renders it
with its own engine, its own fonts and its own pagination. Word and Excel are
the reference implementation. A converted document is what the author saw, not
an approximation of it — which matters here because the PDF is what the model
reads, and a column that moved to another page is a fact the model cannot
recover.

WHAT THIS ADDS OVER THE STANDALONE TOOL
The converter itself is single-user by design. Three things must be true before
it can sit inside a web server:

  1. ONE APARTMENT, ONE THREAD. COM is apartment-threaded. FastAPI runs sync
     endpoints on an anyio worker pool whose threads are recycled and never
     CoInitialize'd, so calling COM from them fails intermittently and in ways
     that look like Office bugs. Every conversion is therefore marshalled onto
     one dedicated thread that owns the apartment for the life of the process.

  2. STRICT SERIALISATION. Two users pressing Prepare at the same moment must
     not drive one Excel instance concurrently. The single worker thread IS the
     queue — callers block until their turn, which is the correct behaviour: a
     conversion takes seconds, and the alternative is a wedged Office process.

  3. NO SILENT DEGRADING. If Office is absent the file FAILS, loudly, with the
     reason recorded. It is never quietly re-rendered by something worse. The
     whole point of this module is fidelity; a fallback that produces a
     plausible-but-different PDF is the one outcome worse than an error, because
     nothing downstream can tell it happened.

Windows + desktop Office only. On any other platform `available()` reports
false and every conversion raises — deliberately, rather than importing a
fallback that would defeat the purpose.
"""
from __future__ import annotations

import logging
import platform
import queue
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("paraplanner.office")

# Extensions this module claims. Anything here is converted or fails; nothing
# here is ever passed through unconverted.
WORD_EXTS = {".doc", ".docx", ".docm", ".rtf", ".odt", ".txt", ".md"}
EXCEL_EXTS = {".xls", ".xlsx", ".xlsm", ".xlsb", ".ods", ".csv", ".tsv"}
SLIDE_EXTS = {".ppt", ".pptx", ".pptm", ".odp"}
OFFICE_EXTS = WORD_EXTS | EXCEL_EXTS | SLIDE_EXTS

# PowerPoint's SaveAs constant for PDF (ppSaveAsPDF). Hard-coded rather than
# read from a typelib: the generated cache is a frequent source of "works on my
# machine" failures and these values are stable across every Office version.
PP_SAVE_AS_PDF = 32


class OfficeUnavailable(RuntimeError):
    """Office cannot be driven on this machine. Not a per-file problem."""


class ConversionFailed(RuntimeError):
    """One file could not be converted. The batch continues without it."""


# --------------------------------------------------------------------------- #
# The single COM thread
# --------------------------------------------------------------------------- #

@dataclass
class _Job:
    fn: Callable[[], object]
    done: threading.Event
    result: object = None
    error: Optional[BaseException] = None


class _ComWorker:
    """One thread, one COM apartment, one Office session, for the whole process.

    Office instances are expensive to start (seconds) and cheap to keep, so the
    session is reused across jobs. It is torn down and rebuilt automatically if
    a conversion wedges it — a wedged Word poisons every later file, so the
    recovery has to be automatic rather than a restart of the server.
    """

    def __init__(self) -> None:
        self._q: "queue.Queue[Optional[_Job]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._converter = None
        self._start_lock = threading.Lock()

    def _ensure_thread(self) -> None:
        with self._start_lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="office-com",
                                            daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        import pythoncom
        pythoncom.CoInitialize()
        try:
            while True:
                job = self._q.get()
                if job is None:
                    return
                try:
                    job.result = job.fn()
                except BaseException as exc:      # noqa: BLE001 — relayed to caller
                    job.error = exc
                finally:
                    job.done.set()
        finally:
            self._teardown()
            try:
                pythoncom.CoUninitialize()
            except Exception:                     # noqa: BLE001
                pass

    def _teardown(self) -> None:
        if self._converter is not None:
            try:
                self._converter.close()
            except Exception:                     # noqa: BLE001
                pass
            self._converter = None

    def submit(self, fn: Callable[[], object], timeout: float) -> object:
        """Run fn on the COM thread and wait. Blocks — that IS the queue."""
        self._ensure_thread()
        job = _Job(fn=fn, done=threading.Event())
        self._q.put(job)
        if not job.done.wait(timeout):
            # The thread is stuck inside a COM call and cannot be interrupted.
            # Abandon it: the daemon thread dies with the process, and the next
            # submit starts a fresh one with a fresh apartment.
            with self._start_lock:
                self._thread = None
                self._converter = None
            raise ConversionFailed(
                f"Office did not respond within {int(timeout)}s and was abandoned. "
                f"The file may be corrupt, password-protected, or waiting on a dialog."
            )
        if job.error is not None:
            raise job.error
        return job.result

    # -- run on the COM thread only ---------------------------------------- #

    def _get_converter(self):
        if self._converter is None:
            from app.services.office_converter import OfficeConverter
            self._converter = OfficeConverter(keep_open=True)
        return self._converter


_worker = _ComWorker()


def shutdown(timeout: float = 25.0) -> None:
    """Quit the Office session this process started. Call once, on the way out.

    WHY THIS HAD TO EXIST. OfficeConverter.close() was already correct — it
    quits Word and Excel, then force-kills only the PIDs it spawned. Nothing
    ever called it. The teardown lived in the COM thread's `finally`, that
    thread is a daemon, and a daemon thread's `finally` does not run when the
    process exits. So every stop left a Word process behind, forever.

    They accumulate silently and they are not harmless: an orphan sitting on a
    modal export dialog blocks the next conversion, and the symptom is
    "RPC server is unavailable" on a machine where the same file converted
    fine an hour earlier. Whether a run works ends up depending on what was
    left over from the last one, which is exactly the kind of intermittence
    nobody can debug from the outside.

    TORN DOWN ON THE COM THREAD, NOT HERE. Office objects belong to the
    apartment that created them; releasing them from another thread is
    undefined. So this posts the stop signal and waits, rather than calling
    close() directly — which would be the obvious thing to write and would be
    wrong.
    """
    w = _worker
    with w._start_lock:
        thread = w._thread
    if thread is None or not thread.is_alive():
        return

    w._q.put(None)                     # the loop returns, and its finally runs
    thread.join(timeout)

    if thread.is_alive():
        # Stuck inside a COM call and not interruptible. The apartment cannot
        # be unwound, but the processes can still be ended — and only the ones
        # this app started, by pid. A person's own open Word is never touched.
        conv = w._converter
        if conv is not None:
            try:
                from app.services.office_converter import _kill_pids
                pids = getattr(conv, "_word_pids", set()) | \
                       getattr(conv, "_excel_pids", set())
                if pids:
                    log.warning("Office thread would not stop; killing %s", pids)
                    _kill_pids(pids)
            except Exception:                      # noqa: BLE001
                pass


# --------------------------------------------------------------------------- #
# Public surface
# --------------------------------------------------------------------------- #

_probe_cache: Optional[dict] = None


def available(refresh: bool = False) -> dict:
    """Can this machine convert? Reports the reason when it cannot.

    CHECKED VIA THE REGISTRY, NOT BY LAUNCHING OFFICE — and cached for the life
    of the process.

    The first version of this launched Word, Excel and PowerPoint and quit each
    one, on every prepare. Three cold starts is fifteen to twenty seconds of the
    user watching nothing happen before the first document is even opened, and
    it then killed the instances the converter was about to need — so a batch
    paid for four Office startups instead of one. Reading the COM registration
    answers the same question in microseconds and starts nothing.

    A registered ProgID is not absolute proof Office will automate; a broken
    install can still fail. But the first real conversion surfaces that with a
    far better message than any probe could.
    """
    global _probe_cache
    if _probe_cache is not None and not refresh:
        return _probe_cache

    if platform.system() != "Windows":
        _probe_cache = {"ok": False, "reason": "not_windows",
                        "detail": f"Office automation needs Windows; this is {platform.system()}."}
        return _probe_cache
    try:
        import win32com.client  # noqa: F401
    except Exception as exc:                      # noqa: BLE001
        _probe_cache = {"ok": False, "reason": "no_pywin32",
                        "detail": f"pywin32 is not installed ({exc})."}
        return _probe_cache

    import winreg
    apps = {}
    for label, prog_id in (("word", "Word.Application"),
                           ("excel", "Excel.Application"),
                           ("powerpoint", "PowerPoint.Application")):
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id + r"\CLSID"))
            apps[label] = True
        except OSError:
            apps[label] = False

    missing = [name for name, ok in apps.items() if not ok]
    if missing:
        _probe_cache = {
            "ok": False, "reason": "office_missing", "apps": apps,
            "detail": (f"Not installed: {', '.join(missing)}. Desktop Office is "
                       f"required — Microsoft 365 web-only will not work."),
        }
    else:
        _probe_cache = {"ok": True, "apps": apps}
    return _probe_cache


def convert_to_pdf(src: Path, dst: Path, timeout: float = 300, show_hidden: bool = False) -> Path:
    """Convert one Office file to PDF. Blocks until the queue reaches it.

    Raises OfficeUnavailable if the machine cannot convert at all, and
    ConversionFailed for a problem with this one file. The distinction matters
    to the caller: the first should stop the batch and tell the user to install
    Office, the second should mark one row failed and carry on.
    """
    src, dst = Path(src), Path(dst)
    ext = src.suffix.lower()
    if ext not in OFFICE_EXTS:
        raise ConversionFailed(f"{src.name}: not an Office format ({ext}).")
    if platform.system() != "Windows":
        raise OfficeUnavailable(
            "Document conversion requires Windows with desktop Word, Excel and "
            "PowerPoint installed. This server is running "
            f"{platform.system()}, so no file can be converted faithfully."
        )
    dst.parent.mkdir(parents=True, exist_ok=True)

    def _run():
        conv = _worker._get_converter()
        if ext in SLIDE_EXTS:
            return _convert_slides(conv, src, dst)
        if ext == ".md":
            # Word will not open a .md by extension. It is plain text, so it is
            # staged as .txt — the bytes are unchanged, only the name Word is
            # shown differs.
            import shutil as _sh, tempfile as _tf
            with _tf.TemporaryDirectory(prefix="md_") as tmp:
                staged = Path(tmp) / (src.stem + ".txt")
                _sh.copy2(src, staged)
                return conv.convert(staged, dst)
        return conv.convert(src, dst, show_hidden=show_hidden)

    try:
        _worker.submit(_run, timeout=timeout)
    except (OfficeUnavailable, ConversionFailed):
        raise
    except Exception as exc:                      # noqa: BLE001
        raise ConversionFailed(f"{src.name}: {exc}") from exc

    if not dst.is_file() or dst.stat().st_size == 0:
        raise ConversionFailed(f"{src.name}: Office produced an empty PDF.")
    return dst


def convert_to_xlsx(src: Path, dst: Path, timeout: float = 300) -> Path:
    """An .xls, .xlsb or .ods workbook re-saved as .xlsx by Excel, so it can be
    read cell by cell. Same failures as convert_to_pdf."""
    src, dst = Path(src), Path(dst)
    if platform.system() != "Windows":
        raise OfficeUnavailable(
            f"Reading {src.suffix.lower()} workbooks needs Windows with desktop Excel. "
            f"This server is running {platform.system()}.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        _worker.submit(lambda: _worker._get_converter().convert(src, dst, as_xlsx=True), timeout=timeout)
    except (OfficeUnavailable, ConversionFailed):
        raise
    except Exception as exc:                      # noqa: BLE001
        raise ConversionFailed(f"{src.name}: {exc}") from exc
    if not dst.is_file() or dst.stat().st_size == 0:
        raise ConversionFailed(f"{src.name}: Excel produced an empty workbook.")
    return dst


def _convert_slides(conv, src: Path, dst: Path) -> Path:
    """PowerPoint -> PDF. Runs on the COM thread.

    The standalone converter covers Word and Excel only; decks appear in client
    packs (fund fact sheets, provider illustrations) often enough to need the
    same treatment rather than a degraded one.

    PowerPoint is the one Office app that will not open a presentation with
    WithWindow=False on every version, so it is opened windowless where
    supported and simply hidden otherwise — never made visible to whoever is
    sitting at the host machine.
    """
    import win32com.client as win32
    import shutil
    import tempfile

    app = getattr(conv, "_powerpoint", None)
    if app is None:
        app = win32.DispatchEx("PowerPoint.Application")
        try:
            app.DisplayAlerts = 1          # ppAlertsNone
        except Exception:                  # noqa: BLE001
            pass
        conv._powerpoint = app             # reused for the rest of the batch

    # Stage through a short temp path: PowerPoint refuses long and UNC paths,
    # exactly as Word and Excel do.
    with tempfile.TemporaryDirectory(prefix="ppt_") as tmp:
        staged_in = Path(tmp) / f"in{src.suffix.lower()}"
        staged_out = Path(tmp) / "out.pdf"
        shutil.copy2(src, staged_in)
        pres = None
        try:
            pres = app.Presentations.Open(str(staged_in), ReadOnly=True,
                                          Untitled=False, WithWindow=False)
            pres.SaveAs(str(staged_out), PP_SAVE_AS_PDF)
        except Exception as exc:           # noqa: BLE001
            raise ConversionFailed(f"{src.name}: PowerPoint export failed — {exc}") from exc
        finally:
            if pres is not None:
                try:
                    pres.Close()
                except Exception:          # noqa: BLE001
                    pass
        if not staged_out.is_file() or staged_out.stat().st_size == 0:
            raise ConversionFailed(f"{src.name}: PowerPoint produced an empty PDF.")
        shutil.move(str(staged_out), str(dst))
    return dst
