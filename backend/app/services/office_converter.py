"""
office_converter.py — High-fidelity Office -> PDF conversion via native COM automation.

VENDORED, essentially unchanged, from the standalone PDFExact tool. Drive it
through `office_bridge`, never directly: this class is not thread-safe and the
bridge owns the COM apartment, the queue and the failure handling.

Drives the Word and Excel engines already installed on this machine, so output is
byte-identical to File > Export > Create PDF in the app itself. No LibreOffice,
no re-implementation of OOXML layout, no font substitution drift.

Windows only. Requires desktop Microsoft Office.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import psutil
import pythoncom
import win32com.client as win32

from app.services import office_retry

log = logging.getLogger("paraplanner.office.converter")

# --- Word enums (hard-coded so we never depend on a generated typelib cache) ---
WD_FORMAT_PDF = 17
WD_OPTIMIZE_FOR_PRINT = 0
WD_EXPORT_ALL_DOCUMENT = 0
WD_EXPORT_DOCUMENT_CONTENT = 0
WD_CREATE_HEADING_BOOKMARKS = 1
WD_ALERTS_NONE = 0

# --- Excel enums ---
XL_TYPE_PDF = 0
XL_QUALITY_STANDARD = 0
XL_PORTRAIT = 1
XL_LANDSCAPE = 2
XL_PAPER_A4 = 9
XL_SHEET_VISIBLE = -1
XL_SHEET_HIDDEN = 0

# Blocks macro-enabled files from throwing a modal prompt that would hang us forever.
MSO_AUTOMATION_SECURITY_FORCE_DISABLE = 3

WORD_EXTS = {".docx", ".doc", ".docm", ".rtf", ".odt", ".txt", ".md"}
EXCEL_EXTS = {".xlsx", ".xls", ".xlsm", ".xlsb", ".ods"}
CSV_EXTS = {".csv", ".tsv"}

SUPPORTED_EXTS = WORD_EXTS | EXCEL_EXTS | CSV_EXTS

# Max width (in characters) a CSV column may auto-fit to before we clamp it.
CSV_MAX_COL_WIDTH = 55


class ConversionError(Exception):
    """A single file failed to convert. Never fatal to the batch."""


@dataclass
class SheetPlan:
    """What we decided to do with one worksheet, surfaced for logging."""

    name: str
    landscape: bool
    header_rows: int
    empty: bool


# --------------------------------------------------------------------------- #
# Process bookkeeping
# --------------------------------------------------------------------------- #


def _snapshot_pids(exe_name: str) -> set[int]:
    """PIDs currently running for an executable, so we can tell ours apart."""
    pids = set()
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if (proc.info["name"] or "").lower() == exe_name.lower():
                pids.add(proc.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def _kill_pids(pids: set[int]) -> None:
    """Force-kill only the instances we spawned. Never touches the user's own."""
    for pid in pids:
        try:
            proc = psutil.Process(pid)
            proc.kill()
            proc.wait(timeout=5)
            log.info("Killed orphaned process %s (pid %s)", proc.name(), pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired):
            continue


# --------------------------------------------------------------------------- #
# The converter
# --------------------------------------------------------------------------- #


def _rmtree_quiet(path: str) -> None:
    """Remove a temp folder without ever raising. A file Office has not released
    yet is retried briefly, then left for the OS to clear — a leftover temp folder
    is harmless, a failed document because of one is not."""
    for _ in range(5):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.3)
    shutil.rmtree(path, ignore_errors=True)


class OfficeConverter:
    """
    Holds one private Word instance and one private Excel instance, reused across
    the whole batch. Reusing beats open/quit-per-file by roughly 10x.

    Uses DispatchEx (not Dispatch) so we get a *separate* process rather than
    hijacking documents the user already has open.

    Not thread-safe by design: COM wants one apartment. Drive it from a single
    worker thread and call CoInitialize there.
    """

    def __init__(self, keep_open: bool = True) -> None:
        self.keep_open = keep_open
        self._word = None
        self._excel = None
        self._word_pids: set[int] = set()
        self._excel_pids: set[int] = set()
        # An instance that failed to let go of a document is not trusted again:
        # it is replaced before the next one rather than after the next failure.
        self._dirty: set[str] = set()
        self._lock = threading.Lock()
        # Word/Excel refuse to start without a Desktop folder under some service
        # accounts; harmless to ensure it exists.
        self._ensure_desktop_dirs()

    # -- lifecycle ---------------------------------------------------------- #

    @staticmethod
    def _ensure_desktop_dirs() -> None:
        for candidate in (
            r"C:\Windows\System32\config\systemprofile\Desktop",
            r"C:\Windows\SysWOW64\config\systemprofile\Desktop",
        ):
            try:
                os.makedirs(candidate, exist_ok=True)
            except OSError:
                pass  # Normal desktop sessions don't need this and can't write here.

    def _get_word(self):
        if self._word is not None:
            return self._word
        before = _snapshot_pids("WINWORD.EXE")
        app = win32.DispatchEx("Word.Application")
        self._word_pids = _snapshot_pids("WINWORD.EXE") - before
        app.Visible = False
        app.DisplayAlerts = WD_ALERTS_NONE
        app.ScreenUpdating = False
        try:
            app.AutomationSecurity = MSO_AUTOMATION_SECURITY_FORCE_DISABLE
        except Exception:
            pass
        try:
            app.Options.SaveInterval = 0  # no autosave interruptions mid-batch
            app.Options.ConfirmConversions = False
            app.Options.UpdateLinksAtOpen = False
        except Exception:
            pass
        # Suppress the "Publishing..." progress dialog that ExportAsFixedFormat
        # otherwise throws onto the desktop of whoever is sitting at the host.
        # Visible=False alone does not stop it: the export runs its own progress
        # UI, and background printing gives it a window to draw into.
        for prop, value in (("Interactive", False),
                            ("DisplayStatusBar", False),
                            ("DisplayRecentFiles", False)):
            try:
                setattr(app, prop, value)
            except Exception:
                pass  # Interactive throws while a modal is up; not worth failing over
        try:
            app.Options.PrintBackground = False
            app.Options.WarnBeforeSavingPrintingSendingMarkup = False
        except Exception:
            pass
        self._word = app
        log.info("Started private Word instance (pids=%s)", self._word_pids)
        return app

    def _get_excel(self):
        if self._excel is not None:
            return self._excel
        before = _snapshot_pids("EXCEL.EXE")
        app = win32.DispatchEx("Excel.Application")
        self._excel_pids = _snapshot_pids("EXCEL.EXE") - before
        app.Visible = False
        app.DisplayAlerts = False
        app.ScreenUpdating = False
        app.EnableEvents = False
        app.AskToUpdateLinks = False
        try:
            app.AutomationSecurity = MSO_AUTOMATION_SECURITY_FORCE_DISABLE
        except Exception:
            pass
        # Same publishing-dialog suppression as Word. Interactive=False is the
        # one that does most of the work: it detaches the instance from the
        # desktop's input queue, so the export has nowhere to put a modal.
        for prop, value in (("Interactive", False),
                            ("DisplayStatusBar", False),
                            ("PrintCommunication", False)):
            try:
                setattr(app, prop, value)
            except Exception:
                pass
        self._excel = app
        log.info("Started private Excel instance (pids=%s)", self._excel_pids)
        return app

    def _recycle_locked(self, kind: str) -> None:
        """Throw away this app's own Word or Excel instance; the next call starts
        a fresh one. Only the process this converter started is touched — never a
        person's own Word. Caller holds the lock."""
        attr, pids = ("_word", self._word_pids) if kind == "word" else ("_excel", self._excel_pids)
        app = getattr(self, attr, None)
        if app is not None:
            office_retry.quit_app(app, f"the private {kind} instance", log)
            setattr(self, attr, None)
        _kill_pids(set(pids))
        pids.clear()
        self._dirty.discard(kind)
        log.warning("Recycled the private %s instance", kind)

    def _recycle(self, kind: str) -> None:
        with self._lock:
            self._recycle_locked(kind)

    def close(self) -> None:
        """Quit both apps and hard-kill anything that refuses to exit."""
        for attr in ("_word", "_excel"):
            app = getattr(self, attr, None)
            if app is None:
                continue
            office_retry.quit_app(app, "Word" if attr == "_word" else "Excel", log)
            setattr(self, attr, None)
        _kill_pids(self._word_pids | self._excel_pids)
        self._word_pids.clear()
        self._excel_pids.clear()

    def __enter__(self) -> "OfficeConverter":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # -- dispatch ----------------------------------------------------------- #

    def convert(self, src: Path, dst: Path, show_hidden: bool = False, as_xlsx: bool = False) -> Path:
        """
        Convert one file to PDF (or, with as_xlsx, save a workbook as .xlsx). Raises ConversionError on failure; the caller
        should log it and carry on with the rest of the batch.
        """
        src = Path(src).resolve()
        dst = Path(dst).resolve()
        if not src.is_file():
            raise ConversionError(f"File not found: {src.name}")

        ext = src.suffix.lower()
        if ext not in SUPPORTED_EXTS:
            raise ConversionError(f"Unsupported format: {ext}")

        dst.parent.mkdir(parents=True, exist_ok=True)

        # Office point-blank refuses some paths (long, UNC, or with a stale MOTW
        # zone marker). Staging through a short local temp dir sidesteps all of it
        # and is also how we defeat Protected View.
        kind = "word" if ext in WORD_EXTS else "excel"
        for attempt in (1, 2):
            tmp = tempfile.mkdtemp(prefix="pdfx_")
            try:
                staged_in = Path(tmp) / f"in{ext}"
                staged_out = Path(tmp) / ("out.xlsx" if as_xlsx else "out.pdf")
                shutil.copy2(src, staged_in)
                _strip_mark_of_the_web(staged_in)

                with self._lock:
                    if ext in WORD_EXTS:
                        self._convert_word(staged_in, staged_out)
                    elif as_xlsx:
                        self._save_as_xlsx(staged_in, staged_out)
                    elif ext in CSV_EXTS:
                        self._convert_excel(staged_in, staged_out, is_csv=True)
                    else:
                        self._convert_excel(staged_in, staged_out, is_csv=False, show_hidden=show_hidden)

                if not staged_out.is_file() or staged_out.stat().st_size == 0:
                    raise ConversionError(f"{src.name}: Office produced an empty file")
                shutil.move(str(staged_out), str(dst))
                return dst
            except ConversionError as exc:
                # The document was not the problem if Office was busy or had
                # gone. Start a fresh instance (ours only) and try once more.
                if attempt == 1 and office_retry.classify(exc) in ("busy", "dead"):
                    log.warning("%s: Office was not responding (%s); starting a fresh instance and retrying",
                                src.name, str(exc)[:160])
                    self._recycle(kind)
                    continue
                raise
            finally:
                # A lock left behind by Office (or an indexer) must not fail a
                # document whose PDF was already written and moved.
                _rmtree_quiet(tmp)
        raise ConversionError(f"{src.name}: conversion did not complete")  # unreachable guard

    # -- Word --------------------------------------------------------------- #

    def _convert_word(self, src: Path, dst: Path) -> None:
        if "word" in self._dirty:
            self._recycle_locked("word")          # the last document would not let go
        word = self._get_word()
        doc = None
        retry = lambda n, e: log.info("%s: Word busy, retry %d", src.name, n)  # noqa: E731
        try:
            doc = office_retry.call_with_retry(lambda: word.Documents.Open(
                FileName=str(src),
                ConfirmConversions=False,
                ReadOnly=True,
                AddToRecentFiles=False,
                PasswordDocument="__nopass__",  # fail fast instead of prompting
                Revert=False,
                Visible=False,
            ), on_retry=retry)
            office_retry.call_with_retry(lambda: doc.ExportAsFixedFormat(
                OutputFileName=str(dst),
                ExportFormat=WD_FORMAT_PDF,
                OpenAfterExport=False,
                OptimizeFor=WD_OPTIMIZE_FOR_PRINT,
                Range=WD_EXPORT_ALL_DOCUMENT,
                Item=WD_EXPORT_DOCUMENT_CONTENT,
                IncludeDocProps=True,
                KeepIRM=True,
                CreateBookmarks=WD_CREATE_HEADING_BOOKMARKS,  # navigable outline
                DocStructureTags=True,  # tagged PDF, keeps tables accessible
                BitmapMissingFonts=True,
                UseISO19005_1=False,
            ), on_retry=retry)
        except Exception as exc:
            raise ConversionError(f"{src.name}: Word export failed — {exc}") from exc
        finally:
            if doc is not None:
                try:
                    office_retry.call_with_retry(lambda: doc.Close(SaveChanges=0))
                except Exception as exc:                  # noqa: BLE001
                    # It used to be swallowed here, and a document Word would not
                    # let go of was how one bad file turned into a whole batch of
                    # failures. Now it is noticed, and the instance replaced.
                    log.warning("%s: Word would not close the document (%s); the instance will be replaced",
                                src.name, str(exc)[:160])
                    self._dirty.add("word")

    # -- Excel -------------------------------------------------------------- #

    def _save_as_xlsx(self, src: Path, dst: Path) -> None:
        """An older or binary workbook, re-saved by Excel so every sheet and cell
        can be read directly. 51 is xlOpenXMLWorkbook."""
        if "excel" in self._dirty:
            self._recycle_locked("excel")
        excel = self._get_excel()
        wb = None
        try:
            wb = excel.Workbooks.Open(Filename=str(src), UpdateLinks=0, ReadOnly=True,
                                      IgnoreReadOnlyRecommended=True, AddToMru=False)
            wb.SaveAs(Filename=str(dst), FileFormat=51)
        except Exception as exc:
            raise ConversionError(f"{src.name}: Excel could not re-save the workbook — {exc}") from exc
        finally:
            if wb is not None:
                try:
                    wb.Close(SaveChanges=False)
                except Exception as exc:                  # noqa: BLE001
                    log.warning("%s: Excel would not close the workbook (%s); the instance will be replaced",
                                src.name, str(exc)[:160])
                    self._dirty.add("excel")

    def _convert_excel(self, src: Path, dst: Path, is_csv: bool, show_hidden: bool = False) -> None:
        if "excel" in self._dirty:
            self._recycle_locked("excel")
        excel = self._get_excel()
        wb = None
        try:
            wb = excel.Workbooks.Open(
                Filename=str(src),
                UpdateLinks=0,
                ReadOnly=True,
                IgnoreReadOnlyRecommended=True,
                AddToMru=False,
                Local=True,  # honours regional list separators in CSVs
            )

            plans = self._prepare_sheets(excel, wb, is_csv=is_csv, show_hidden=show_hidden)
            if all(p.empty for p in plans):
                raise ConversionError(f"{src.name}: workbook has no printable content")

            wb.ExportAsFixedFormat(
                Type=XL_TYPE_PDF,
                Filename=str(dst),
                Quality=XL_QUALITY_STANDARD,
                IncludeDocProperties=True,
                IgnorePrintAreas=False,  # respect print areas you've already set
                OpenAfterPublish=False,
            )
        except ConversionError:
            raise
        except Exception as exc:
            raise ConversionError(f"{src.name}: Excel export failed — {exc}") from exc
        finally:
            if wb is not None:
                try:
                    wb.Close(SaveChanges=False)
                except Exception as exc:                  # noqa: BLE001
                    log.warning("%s: Excel would not close the workbook (%s); the instance will be replaced",
                                src.name, str(exc)[:160])
                    self._dirty.add("excel")

    def _prepare_sheets(self, excel, wb, is_csv: bool, show_hidden: bool = False) -> list[SheetPlan]:
        """
        The part that actually decides whether your cashflow is readable.

        Excel has no natural page boundaries, so a wide projection gets sliced
        into anonymous number-walls unless we fit-to-width and repeat the header
        rows. This is exactly where iLovePDF/LibreOffice output falls apart.
        """
        plans: list[SheetPlan] = []

        # Each PageSetup write round-trips to the printer driver (~100ms+).
        # Batching them behind PrintCommunication takes a 30-sheet workbook from
        # minutes to seconds.
        try:
            excel.PrintCommunication = False
        except Exception:
            pass

        margin_narrow = excel.InchesToPoints(0.25)
        margin_head = excel.InchesToPoints(0.2)

        try:
            for ws in wb.Worksheets:
                if ws.Visible != XL_SHEET_VISIBLE:
                    if not show_hidden:
                        continue
                    ws.Visible = XL_SHEET_VISIBLE     # read-only copy, never saved

                used = ws.UsedRange
                is_empty = excel.WorksheetFunction.CountA(used) == 0
                if is_empty:
                    # A blank visible sheet makes ExportAsFixedFormat throw.
                    # Hide it — we opened read-only and never save, so this is
                    # discarded when the workbook closes.
                    ws.Visible = XL_SHEET_HIDDEN
                    plans.append(SheetPlan(ws.Name, False, 0, True))
                    continue

                if is_csv:
                    self._autofit_columns(ws)
                    used = ws.UsedRange

                landscape = self._prefers_landscape(used)
                header_rows = self._detect_header_rows(used)

                ps = ws.PageSetup
                ps.Orientation = XL_LANDSCAPE if landscape else XL_PORTRAIT
                try:
                    ps.PaperSize = XL_PAPER_A4
                except Exception:
                    pass  # driver may not offer A4; keep its default
                ps.Zoom = False  # must be False before FitToPages takes effect
                ps.FitToPagesWide = 1  # squeeze to one page across
                ps.FitToPagesTall = False  # let it run as long as it needs
                ps.LeftMargin = ps.RightMargin = margin_narrow
                ps.TopMargin = ps.BottomMargin = margin_narrow
                ps.HeaderMargin = ps.FooterMargin = margin_head
                ps.CenterHorizontally = True
                ps.CenterVertically = False
                ps.PrintGridlines = False
                if header_rows:
                    first = used.Row
                    last = used.Row + header_rows - 1
                    ps.PrintTitleRows = f"${first}:${last}"  # repeat on every page
                ps.CenterFooter = "&P / &N"  # page x of y

                plans.append(SheetPlan(ws.Name, landscape, header_rows, False))
        finally:
            try:
                excel.PrintCommunication = True
            except Exception:
                pass

        for p in plans:
            if not p.empty:
                log.debug(
                    "Sheet %r: %s, %d header row(s) repeated",
                    p.name,
                    "landscape" if p.landscape else "portrait",
                    p.header_rows,
                )
        return plans

    @staticmethod
    def _autofit_columns(ws) -> None:
        """CSVs arrive with default column widths; size them, then clamp."""
        try:
            ws.Columns.AutoFit()
            for col in ws.UsedRange.Columns:
                if col.ColumnWidth > CSV_MAX_COL_WIDTH:
                    col.ColumnWidth = CSV_MAX_COL_WIDTH
                    col.WrapText = True
            ws.Rows.AutoFit()
        except Exception as exc:
            log.debug("AutoFit skipped: %s", exc)

    @staticmethod
    def _prefers_landscape(used) -> bool:
        """Compare the block's real width and height in points."""
        try:
            return float(used.Width) > float(used.Height)
        except Exception:
            return True  # cashflow projections are wide far more often than tall

    @staticmethod
    def _detect_header_rows(used, max_scan: int = 8) -> int:
        """
        Walk down from the top; a row counts as header while it is mostly text.
        The first mostly-numeric row is where the data starts.

        Read as one bulk .Value call — per-cell COM access would be glacial.
        """
        try:
            n_rows = min(int(used.Rows.Count), max_scan)
            n_cols = min(int(used.Columns.Count), 30)
            if n_rows < 2:
                return 0

            block = used.Resize(n_rows, n_cols).Value
            if not isinstance(block, tuple):
                return 0

            header = 0
            for row in block:
                cells = row if isinstance(row, tuple) else (row,)
                filled = [c for c in cells if c is not None and str(c).strip()]
                if not filled:
                    header += 1  # blank spacer row still belongs to the title block
                    continue
                numeric = sum(1 for c in filled if isinstance(c, (int, float)))
                if numeric / len(filled) > 0.4:
                    break  # data starts here
                header += 1
            return min(header, 6)
        except Exception as exc:
            log.debug("Header detection fell back to 1 row: %s", exc)
            return 1


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _strip_mark_of_the_web(path: Path) -> None:
    """
    Delete the NTFS Zone.Identifier stream. Without this, anything that came from
    a browser or email opens in Protected View, which silently blocks COM export.
    """
    try:
        os.remove(f"{path}:Zone.Identifier")
    except OSError:
        pass  # no marker present, which is the common case


def office_available() -> dict[str, bool]:
    """Probe for Word and Excel so the UI can report status before any upload."""
    pythoncom.CoInitialize()
    found = {}
    for label, prog_id in (("word", "Word.Application"), ("excel", "Excel.Application")):
        try:
            app = win32.DispatchEx(prog_id)
            app.Quit()
            found[label] = True
        except Exception:
            found[label] = False
    return found


def output_name_for(src: Path) -> str:
    return f"{Path(src).stem}.pdf"
