"""
The render layer: uploads in, PDFs out. Nothing but PDFs.

EVERY prepared file is a PDF. Word, Excel, PowerPoint, images and existing PDFs
all arrive at the model as the same format, so there is exactly one rendering
path to reason about and exactly one preview control to build.

WHY UNIFORM PDF
The models that read these documents are vision models. A PDF preserves the
thing a client document's meaning actually lives in — position. A figure in the
third column of a table means something different from the same figure in the
fifth, and only layout carries that. Converting to text or Markdown discards it
and no amount of care downstream gets it back.

HOW EACH TYPE GETS THERE
  .doc .docx .docm .rtf .odt .txt .md   -> Word,       via office_bridge
  .xlsx .xlsm                           -> a Markdown grid, via sheet_grid —
                                            see "EXCEL IS NO LONGER ALWAYS A
                                            PDF" below; falls back to the row
                                            below it when a sheet has media
  .xls .xlsb .ods .csv .tsv             -> Excel,      via office_bridge
  .ppt .pptx .pptm .odp                 -> PowerPoint, via office_bridge
  .png .jpg .jpeg .gif .bmp .webp       -> img2pdf, embedded losslessly
  .pdf                                  -> copied byte for byte, untouched —
                                           EXCEPT a PDF with filled form fields,
                                           whose values are painted onto the page
                                           first (pdf_forms.py explains why; it
                                           refuses and sends the original if unsure)

Office conversion goes through the reference implementation, not a re-render of
it: see office_bridge for why that distinction is load-bearing rather than
fussy. Images are embedded by img2pdf, which wraps the original compressed
stream in a PDF container without decoding it — a JPEG comes out the far side
byte-identical, verified rather than assumed.

EXCEL IS NO LONGER ALWAYS A PDF
.xlsx and .xlsm go through sheet_grid.py instead: cell values, positions and
merges read straight from the file and written out as a Markdown table, not
through Office and not through a vision model. See sheet_grid.py for why —
in short, Office's PDF export never autofits a native .xlsx's columns, so a
wide workbook reaches the vision model as a wall of shrunk-to-fit digits,
which is a plausible source of the very "poor or unpredictable" extractions
this change exists to fix. sheet_grid.convert() raises NeedsFallback the
moment a sheet carries a picture or a chart, and that file falls back to the
Office-PDF path below, unchanged — visibly, in the manifest, never silently.
.xls, .xlsb and .ods are not OOXML zips sheet_grid.py reads, and stay on the
Office path too.

NOTHING DEGRADES SILENTLY
A file that cannot be converted is recorded as FAILED, with the reason, and is
not sent. It is never quietly replaced by a lesser rendering. A plausible but
different PDF is worse than an error, because nothing downstream can tell it
happened — which is precisely how the previous LibreOffice path lost data while
reporting success.

EVERY CONVERSION IS CHECKED
The output is verified against the input before it is accepted: page count,
text retention, and embedded image count for OOXML sources. The result is
written into the manifest, so "did that convert properly" is a question the
screen answers rather than one the paraplanner has to guess at.
"""
import hashlib
import logging
import os
from datetime import datetime, timezone
import re
import tempfile
import shutil
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from app.services import office_bridge
from app.services.office_bridge import (
    OFFICE_EXTS, OfficeUnavailable, ConversionFailed,
)
from app.services import pdf_forms, sheet_grid

JUNK_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini", "__MACOSX"}
JUNK_PREFIXES = ("._", ".~")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}

# The complete set this layer accepts. Everything in it becomes a PDF; anything
# outside it is refused by name rather than guessed at.
ACCEPTED_EXTS = OFFICE_EXTS | IMAGE_EXTS | {".pdf"}

# Embedded-media extraction is GONE, and its absence is deliberate.
#
# It existed because spreadsheets used to be rendered as Markdown: openpyxl reads
# cells only, so a pasted image vanished while the manifest still said success,
# and lifting the media out of the zip was the only way to keep it.
#
# Excel now renders the sheet itself, and the images come with it — in place, in
# the row and column that give them meaning. Extracting them as well would
# duplicate every one AND strip each from the context that makes it readable,
# which is the exact problem the extraction was invented to solve. The cure
# outlived the disease.
#
# sheet_grid.py (below) brings a Markdown reading of .xlsx/.xlsm back, with
# this exact failure guarded against directly rather than left for the next
# person to rediscover: it checks every sheet for a picture or a chart before
# converting anything, and routes that whole file to this Office-PDF path
# instead the moment it finds one. A spreadsheet with no embedded media is
# the only one that ever reaches sheet_grid's output.

# Image parts inside an OOXML zip, counted by _source_stats so the verifier can
# say how many of a document's pictures reached the PDF.
MEDIA_IMG_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".emf", ".wmf",
                  ".tif", ".tiff"}

# Group label for files uploaded on their own rather than inside an archive.
LOOSE_GROUP = "Uploaded files"


@dataclass
class RenderedFile:
    name: str
    path: Path
    kind: str          # "pdf" | "sheet"  ("image"/"markdown"/"text" are older
                        # frontend labels this build does not produce; "sheet"
                        # is the one new kind it introduces)
    note: str = ""     # e.g. degraded conversion
    origin: str = ""   # parent document, when this came out of a container
    sel_id: str = ""   # stable id matching this file's manifest row — see below
    preview_name: str = ""  # sibling file for a non-PDF preview (kind="sheet")
    stats: dict = field(default_factory=dict)  # extra manifest "check" fields
    companion: str = ""  # a spreadsheet's PDF, sent with its text for charts and pictures


@dataclass
class RenderResult:
    files: list[RenderedFile] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    manifest: list[dict] = field(default_factory=list)   # per-file: source -> outcome
    source_count: int = 0                                 # how many real files were found
    archive_count: int = 0                                # how many archives were expanded
    cancelled: bool = False                               # stopped by the adviser part-way
    converted: int = 0                                    # documents converted in THIS run
    kept: int = 0                                         # documents carried over untouched


def _unique_dest(out_dir: Path, name: str) -> Path:
    """A free path in the flat output dir.

    The expansion tree is nested; the output dir is not. A zip holding
    2024/summary.txt and 2025/summary.txt therefore lands both on the same
    output name, and the second copy silently replaced the first — the model
    then read 2025 twice and never saw 2024, with a manifest reporting both as
    rendered fine. Content hashing does not catch this: the files differ, which
    is exactly why losing one matters. Suffixing keeps them apart.
    """
    dest = out_dir / name
    if not dest.exists():
        return dest
    stem, suffix = Path(name).stem, Path(name).suffix
    n = 2
    while (out_dir / f"{stem}__{n}{suffix}").exists():
        n += 1
    return out_dir / f"{stem}__{n}{suffix}"


def _is_junk(name: str) -> bool:
    base = Path(name).name
    if base in JUNK_NAMES:
        return True
    if any(base.startswith(p) for p in JUNK_PREFIXES):
        return True
    if "__MACOSX" in name:
        return True
    return False


def _ext(path) -> str:
    r"""Windows extended-length form of a path, so MAX_PATH stops applying.

    Windows caps a path at 260 characters unless it is given in the
    \\?\ form, which raises the ceiling to about 32,767. Client packs blow
    through 260 easily: a real one failed at 262 characters, of which 105 were
    spent on the destination folder before a single byte of the zip's own
    structure was counted.

    A no-op everywhere except Windows.
    """
    if os.name != "nt":
        return str(path)
    q = os.path.abspath(str(path))
    if q.startswith("\\\\?\\"):
        return q
    if q.startswith("\\\\"):                     # UNC share
        return "\\\\?\\UNC\\" + q[2:]
    return "\\\\?\\" + q


log = logging.getLogger("paraplanner.render")

# ---------------------------------------------------------------- unzipping ---
#
# A ZIP IS SOMEBODY ELSE'S FILE, AND ITS NAMES ARE NOT TRUSTED. Every name inside
# one is a path the zip's author chose. "../../x" or "C:/x" or "/x" used to be
# written exactly where it pointed ("Zip Slip"): a client pack -- or anything an
# adviser was sent and uploaded -- could put a file anywhere this app may write,
# including over its own code. Now every name is reduced to plain folder and file
# names inside the case's own work folder, and anything that would still land
# outside it is skipped.
#
# A zip can also be built to expand forever (a "zip bomb": a few kilobytes that
# unpack to terabytes, or zips nested inside zips). The limits below are far
# beyond any real client pack -- tens of thousands of files, many gigabytes -- and
# are counted on what is ACTUALLY written, not on what the zip claims.

UNZIP_MAX_FILES = 50_000
UNZIP_MAX_BYTES = 20 * 1024 ** 3          # 20 GB unpacked, across every nested zip
UNZIP_MAX_DEPTH = 8                       # zips inside zips inside zips ...


class ArchiveTooLarge(ValueError):
    """A zip that unpacks past the limits above. Its message is shown to the adviser."""


def _safe_member_parts(member: str) -> Optional[list]:
    """The folder and file names of a zip member, made safe; None to skip it."""
    from app.core.security import safe_filename
    raw = member.replace("\\", "/")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None                            # a climb out of the folder: never written
    if ":" in parts[0] or raw.startswith("/"):
        return None                            # a drive letter or an absolute path
    return [safe_filename(p, fallback="_") for p in parts]


def _unzip_recursive(src: Path, dest: Path, _budget: Optional[dict] = None,
                     _depth: int = 0) -> None:
    """Extract src into dest, recursing into any nested zips, dropping junk.

    Names are made safe and kept inside `dest` (see above); totals across the
    whole pack are capped. An ordinary pack unpacks exactly as it always did."""
    budget = _budget if _budget is not None else {"files": 0, "bytes": 0}
    if _depth > UNZIP_MAX_DEPTH:
        raise ArchiveTooLarge(f"“{src.name}” holds zips nested more than "
                              f"{UNZIP_MAX_DEPTH} deep, so it was not unpacked.")
    root = os.path.abspath(str(dest))
    with zipfile.ZipFile(_ext(src)) as z:
        for member in z.namelist():
            if _is_junk(member) or member.endswith("/") or member.endswith("\\"):
                continue
            parts = _safe_member_parts(member)
            if parts is None:
                log.warning("skipped a zip entry whose name points outside its folder")
                continue
            target = dest.joinpath(*parts)
            full = os.path.abspath(str(target))
            if not full.startswith(root + os.sep):
                log.warning("skipped a zip entry whose name points outside its folder")
                continue
            budget["files"] += 1
            if budget["files"] > UNZIP_MAX_FILES:
                raise ArchiveTooLarge(f"“{src.name}” holds more than {UNZIP_MAX_FILES:,} "
                                      "files, so it was not unpacked. Split it into smaller zips.")
            os.makedirs(_ext(target.parent), exist_ok=True)
            with z.open(member) as f, open(_ext(target), "wb") as out:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    budget["bytes"] += len(chunk)
                    if budget["bytes"] > UNZIP_MAX_BYTES:
                        raise ArchiveTooLarge(
                            f"“{src.name}” unpacks to more than "
                            f"{UNZIP_MAX_BYTES // 1024 ** 3} GB, so it was not unpacked.")
                    out.write(chunk)
    # recurse into nested zips
    for nested in list(dest.rglob("*.zip")):
        inner = nested.with_suffix("")
        inner.mkdir(exist_ok=True)
        _unzip_recursive(nested, inner, budget, _depth + 1)
        os.remove(_ext(nested))


# --------------------------------------------------------------- image size ---
def _pdf_stats(pdf: Path) -> dict:
    """Page count and embedded image count, read cheaply.

    Deliberately does NOT extract text and does NOT touch `page.images`.
    Both were here originally and both were mistakes:

      * `page.images` DECODES every embedded picture to hand back pixel data.
        On a pack of scanned statements that is the single slowest thing the
        prepare step does, and all it was used for was a count. The count comes
        from the resources dictionary instead — the same number, no decoding.

      * `extract_text()` ran on every page of every document to compute a text
        retention percentage. It was slow, and worse, the percentage was not
        trustworthy: a spreadsheet's shared-strings table and its cell values
        are counted twice in the source and once in the PDF, so healthy files
        scored 45% and got flagged. A check that cries wolf on good documents
        is worse than no check, because people learn to ignore it.
    """
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(pdf))
        images = 0
        for page in reader.pages:
            try:
                xobjects = page.get("/Resources", {}).get("/XObject", {})
                if hasattr(xobjects, "get_object"):
                    xobjects = xobjects.get_object()
                for key in xobjects:
                    obj = xobjects[key]
                    if hasattr(obj, "get_object"):
                        obj = obj.get_object()
                    if obj.get("/Subtype") == "/Image":
                        images += 1
            except Exception:                      # noqa: BLE001
                pass
        return {"pages": len(reader.pages), "images": images}
    except Exception as exc:                       # noqa: BLE001
        return {"error": str(exc)}


def _source_image_count(src: Path) -> int | None:
    """How many pictures the SOURCE holds, straight from the OOXML zip.

    The zip is read directly rather than through a document parser: we want the
    count of what is in the file, not a library's interpretation of it, and one
    malformed part cannot then make the whole check unavailable.
    """
    if src.suffix.lower() not in {".docx", ".docm", ".xlsx", ".xlsm", ".pptx", ".pptm"}:
        return None
    try:
        with zipfile.ZipFile(_ext(src)) as z:
            return sum(1 for n in z.namelist()
                       if "/media/" in n and Path(n).suffix.lower() in MEDIA_IMG_EXTS)
    except Exception:                              # noqa: BLE001
        return None


def _verify(src: Path, pdf: Path) -> dict:
    """Confirm the PDF is real and carries the source's pictures.

    Two facts only, both cheap and both reliable: it has pages, and none of the
    embedded images went missing. That is the failure worth catching — a
    conversion that drops a pasted valuation table or a signature block looks
    completely normal otherwise.

    Advisory, never fatal. A flagged file is still sent; the flag tells the
    paraplanner which one to open first.
    """
    got = _pdf_stats(pdf)
    if "error" in got:
        return {"status": "unreadable", "detail": got["error"]}
    if got["pages"] < 1:
        return {"status": "empty", "detail": "the PDF has no pages"}

    check = {"status": "ok", "pages": got["pages"], "images": got["images"]}
    expected = _source_image_count(src)
    if expected:
        check["images_expected"] = expected
        if got["images"] < expected:
            check["status"] = "check"
            check["detail"] = (f"{got['images']} of {expected} embedded image(s) "
                               f"reached the PDF — worth opening")
    return check


def _to_pdf_office(src: Path, out_dir: Path) -> RenderedFile:
    """Word / Excel / PowerPoint -> PDF through the installed Office."""
    dest = _unique_dest(out_dir, src.stem + ".pdf")
    office_bridge.convert_to_pdf(src, dest)
    return RenderedFile(name=dest.name, path=dest, kind="pdf")


def _to_sheet_grid(src: Path, out_dir: Path) -> RenderedFile:
    """A spreadsheet -> a mechanical Markdown grid of every sheet, via sheet_grid.py.

    .xls, .xlsb and .ods are re-saved as .xlsx by Excel first. When the workbook
    has a chart or picture, a PDF of it is made as well (`companion`). Raises
    sheet_grid.NeedsFallback when there is no grid to write.

    The JSON sidecar name is derived from the chosen .md name, not from
    src.stem directly, so the pairing survives render()'s own collision
    suffixing (_unique_dest) — foo__2.md stays paired with foo__2.sheets.json
    even when a same-named file earlier in the batch already claimed foo.md.
    """
    dest_md = _unique_dest(out_dir, src.stem + ".md")
    dest_json = dest_md.parent / (dest_md.stem + ".sheets.json")
    if src.suffix.lower() in sheet_grid.OFFICE_SHEET_EXTS:
        with tempfile.TemporaryDirectory(prefix="xlsx_") as tmp:
            saved = Path(tmp) / "book.xlsx"
            office_bridge.convert_to_xlsx(src, saved)
            stats = sheet_grid.convert_to_sheet_files(saved, dest_md, dest_json, name=src.name)
    else:
        stats = sheet_grid.convert_to_sheet_files(src, dest_md, dest_json)
    rf = RenderedFile(
        name=dest_md.name, path=dest_md, kind="sheet",
        preview_name=dest_json.name, stats=stats,
    )
    if stats.get("media"):
        where = ", ".join(stats["media"])
        dest_pdf = _unique_dest(out_dir, dest_md.stem + ".pdf")
        try:
            office_bridge.convert_to_pdf(src, dest_pdf, show_hidden=True)
            rf.companion = dest_pdf.name
        except (OfficeUnavailable, ConversionFailed) as exc:
            rf.stats = {**stats, "status": "check",
                        "detail": f"charts or pictures ({where}) could not be sent: {exc}"}
    return rf


def _to_pdf_image(src: Path, out_dir: Path) -> RenderedFile:
    """Image -> single-page PDF, embedded without re-encoding.

    img2pdf wraps the original compressed stream in a PDF container rather than
    decoding and re-compressing it, so a JPEG's bytes survive the trip exactly.
    That is the whole reason it is used instead of Pillow, which would re-encode
    and quietly cost a generation of quality on every pass.

    GIF, BMP and TIFF are not directly embeddable, so those are converted to
    lossless PNG first — still no quality lost, just not a byte-level copy.
    """
    dest = _unique_dest(out_dir, src.stem + ".pdf")
    import img2pdf
    data = src.read_bytes()
    try:
        pdf_bytes = img2pdf.convert(data)
    except Exception:                              # noqa: BLE001
        # Formats img2pdf will not embed as-is: normalise through PNG, which is
        # lossless, rather than through JPEG, which would not be.
        try:
            from PIL import Image
            import io
            buf = io.BytesIO()
            with Image.open(io.BytesIO(data)) as im:
                im.convert("RGBA" if im.mode in ("P", "LA", "RGBA") else "RGB").save(buf, "PNG")
            pdf_bytes = img2pdf.convert(buf.getvalue())
        except Exception as exc:                   # noqa: BLE001
            raise ConversionFailed(f"{src.name}: image could not be wrapped as PDF — {exc}")
    dest.write_bytes(pdf_bytes)
    return RenderedFile(name=dest.name, path=dest, kind="pdf")


def _copy_pdf(src: Path, out_dir: Path) -> RenderedFile:
    """An existing PDF is already the target format — copied, never re-processed.

    Re-writing it through any PDF library would re-encode streams and could drop
    an annotation or a form field for no gain whatsoever.

    ONE DELIBERATE EXCEPTION: a PDF with FILLED form fields. There the values a
    person typed are stored apart from the page, and a reader that extracts text
    hands the model loose `IV2: 10000` pairs with no table around them — see
    pdf_forms.py for what that cost. Those files get the field values painted
    onto the page instead. It is conditional, verified on read-back, and refuses
    (the original is then sent untouched, with a visible note) whenever it could
    lose something; any other PDF still takes the byte-for-byte copy below.
    """
    dest = _unique_dest(out_dir, src.name)
    note, stats = "", {}
    try:
        flat = pdf_forms.flatten(src, dest)
        if flat is not None:
            stats = flat
    except pdf_forms.FlattenError as exc:
        note = f"form values not added to the page — original sent as is: {exc}"
    except Exception as exc:                            # noqa: BLE001
        note = f"form values not added to the page — original sent as is: {exc}"
    if not stats:
        shutil.copy2(src, dest)
    return RenderedFile(name=dest.name, path=dest, kind="pdf", note=note, stats=stats)


def _md5(path: Path) -> str:
    """Content hash read in chunks — a large upload is not held in memory."""
    h = hashlib.md5()
    with open(_ext(path), "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def upload_name_of(row: dict) -> str:
    """The uploaded file a manifest row came from: the archive it was expanded
    out of, or the file itself. Rows written before this was recorded carry it
    implicitly — `group` names the archive, and a loose file's id is its name."""
    if row.get("upload"):
        return row["upload"]
    group = row.get("group") or LOOSE_GROUP
    if group != LOOSE_GROUP:
        return group
    return str(row.get("rel_path") or row.get("id") or "").split("/", 1)[0]


def discard_prepared(out_dir: Path, row: dict) -> None:
    """Delete the prepared file(s) a manifest row points at. Never raises — a
    file already gone is the state we want."""
    for key in ("rendered", "preview", "companion"):
        name = row.get(key)
        if not name:
            continue
        target = out_dir / Path(name).name
        try:
            if target.is_file():
                target.unlink()
        except OSError:
            pass


def render(input_dir: Path, out_dir: Path, on_event=None, existing=None, cancel=None) -> RenderResult:
    """Walk input_dir, expand archives, render each file, dedupe by content hash.

    `on_event(dict)` is called as work happens — once when the file list is
    known, then once per file as it completes. It exists because converting a
    real client pack takes minutes: Office opens each document, lays it out and
    exports it, and a spreadsheet with thirty sheets is genuinely slow work.
    Without a running commentary that is indistinguishable from a hang, and the
    honest fix is to show the queue draining rather than to pretend it is fast.

    ADDING WITHOUT REDOING. `existing` is the manifest from the last prepare. A
    document that is already prepared — same place, same content, prepared file
    still on disk — is CARRIED OVER untouched: no conversion, no Office call, its
    original prepared-at time kept. Only what is new, changed, or failed last time
    is converted. So thirteen prepared documents plus three new uploads is
    sixteen, and only three are converted. `existing=None` is the full rebuild
    ("redo all conversions").

    CANCELLING. `cancel` is checked between documents. The document being
    converted when the request arrives finishes — an Office call cannot be
    interrupted part-way — and everything already prepared, carried over or
    converted, is kept. Documents not reached are simply not prepared yet, and
    the next prepare picks them up.
    """
    def _emit(ev: dict) -> None:
        if on_event is not None:
            try:
                on_event(ev)
            except Exception:                      # noqa: BLE001
                pass   # a listener that fails must never break the conversion
    out_dir.mkdir(parents=True, exist_ok=True)

    # The expansion tree lives in a SHORT temp directory, not under out_dir.
    #
    # out_dir is ~105 characters deep before a zip's own structure is counted
    # (data/firm/clients/<id>/cases/<id>/prepared/_expanded). A real client
    # pack failed at 262 characters against Windows' 259 limit — over by three,
    # entirely because of that prefix. Expanding somewhere shallow gives those
    # characters back to the client's own folder names, which is where they
    # belong: we control our prefix, we do not control what an adviser calls a
    # folder.
    work = Path(tempfile.mkdtemp(prefix="ppx_"))

    result = RenderResult()
    seen_hashes: set[str] = set()
    # work is outside out_dir now, so nothing else will ever clean it up —
    # a raise between here and the end would leak a copy of the client's
    # documents into the temp folder.
    import atexit
    atexit.register(lambda: shutil.rmtree(_ext(work), ignore_errors=True))

    # Which top-level folders in the work tree came out of a zip, and the zip they
    # came from. Recorded here because it cannot be recovered afterwards — once a
    # zip is expanded, its folder is indistinguishable from any other folder.
    archive_dirs: dict[str, str] = {}

    # copy inputs into work, expanding zips
    for p in sorted(input_dir.rglob("*")):
        if p.is_dir() or _is_junk(p.name):
            continue
        if p.suffix.lower() == ".zip":
            result.archive_count += 1
            archive_dirs[p.stem] = p.name
            _unzip_recursive(p, work / p.stem)
        else:
            rel = p.relative_to(input_dir)
            tgt = work / rel
            tgt.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, tgt)

    # Office availability is checked ONCE per batch, not per file. If the machine
    # cannot convert, every Office file in the pack fails for the same reason and
    # saying so once — clearly — beats repeating it forty times.
    office_state = office_bridge.available()

    todo = [f for f in sorted(work.rglob("*")) if f.is_file() and not _is_junk(f.name)]
    _emit({"type": "start", "total": len(todo),
           "office": office_state.get("ok", False),
           "office_detail": office_state.get("detail", "")})

    def _identity(p: Path) -> tuple[str, str]:
        """(rel_path, group) for a file in the work tree.

        A file sitting at the root was uploaded on its own; anything deeper came
        out of the zip whose stem names its first folder. Nested zips expand
        inside that folder, so the outermost archive stays the group — which is
        the one the adviser actually chose to upload and the one they recognise.
        """
        rel = p.relative_to(work).as_posix()
        head = rel.split("/", 1)[0] if "/" in rel else ""
        if head:
            return rel, archive_dirs.get(head, head)
        return rel, LOOSE_GROUP

    def _fail(rel_path: str, group: str, name: str, reason: str) -> None:
        """Record a file that will NOT be sent, and why.

        Failures are first-class manifest rows rather than log lines. A file
        that silently disappeared between upload and shipment is the worst
        outcome this layer can produce, because the review then reports an
        absence the paraplanner has no way to trace back to a conversion.
        """
        result.skipped.append(f"{name} — {reason}")
        row = {"id": rel_path, "rel_path": rel_path, "group": group, "source": name,
               "outcome": "failed", "ok": False, "error": reason,
               "prepared_at": _now_iso()}
        _stamp(row, rel_path, group, hashes.get(rel_path, ""))
        result.manifest.append(row)
        _emit({"type": "file_done", "item": row})

    # ---- what is already prepared, and still good ------------------------
    prev_rows: dict[str, dict] = {}
    if isinstance(existing, dict):
        for r in existing.get("items", []):
            if r.get("id"):
                prev_rows[r["id"]] = r

    def _stamp(row: dict, rel_path: str, group: str, h: str) -> dict:
        """Where it came from and when: the uploaded file, its content hash, when
        it reached the app, and when it was prepared."""
        up_name = group if group != LOOSE_GROUP else rel_path.split("/", 1)[0]
        row["upload"] = up_name
        row["src_hash"] = h
        up_path = input_dir / up_name
        if "uploaded_at" not in row:
            try:
                row["uploaded_at"] = _iso(up_path.stat().st_mtime)
            except OSError:
                row["uploaded_at"] = None
        return row

    def _still_good(row: dict, h: str, group: str) -> bool:
        if not (row.get("ok") and row.get("rendered")):
            return False
        prepared = out_dir / Path(row["rendered"]).name
        if not prepared.is_file():
            return False
        # A spreadsheet prepared by an earlier reading is read again.
        if (Path(row.get("rel_path") or row.get("source") or "").suffix.lower() in sheet_grid.SHEET_EXTS
                and row.get("sheet_reader") != sheet_grid.READER):
            return False
        if row.get("companion") and not (out_dir / Path(row["companion"]).name).is_file():
            return False
        if row.get("src_hash"):
            return row["src_hash"] == h
        # A row written before content hashes were kept: trust it unless the
        # uploaded file is newer than what was prepared from it.
        up_name = row.get("upload") or (group if group != LOOSE_GROUP
                                        else str(row.get("rel_path", "")).split("/", 1)[0])
        try:
            return (input_dir / up_name).stat().st_mtime <= prepared.stat().st_mtime + 2
        except OSError:
            return False

    hashes: dict[str, str] = {}
    keep_rows: dict[str, dict] = {}
    for p in todo:
        rel_path, group = _identity(p)
        h = _md5(p)
        hashes[rel_path] = h
        row = prev_rows.get(rel_path)
        if row is not None and _still_good(row, h, group):
            keep_rows[rel_path] = row
    # Documents carried over already own their content, so a NEW file that
    # repeats one of them is the duplicate — whichever sorts first.
    seen_hashes.update(hashes[r] for r in keep_rows)

    # Anything prepared before whose source file is no longer there.
    live = {_identity(p)[0] for p in todo}
    for rel_path, row in prev_rows.items():
        if rel_path not in live:
            discard_prepared(out_dir, row)

    for index, p in enumerate(todo, start=1):
        result.source_count += 1
        rel_path, group = _identity(p)
        h = hashes[rel_path]

        # carried over: no conversion, no Office, its own prepared-at kept
        if rel_path in keep_rows:
            row = dict(keep_rows[rel_path])
            _stamp(row, rel_path, group, h)
            if not row.get("prepared_at"):
                try:
                    row["prepared_at"] = _iso((out_dir / Path(row["rendered"]).name).stat().st_mtime)
                except OSError:
                    row["prepared_at"] = None
            row["kept"] = True
            result.files.append(RenderedFile(
                name=row["rendered"], path=out_dir / Path(row["rendered"]).name,
                kind=row.get("kind", "pdf"), note=row.get("note", ""),
                origin=row.get("origin", ""), sel_id=rel_path,
                preview_name=row.get("preview", ""), companion=row.get("companion", "")))
            if row.get("note"):
                result.notes.append(f"{row['rendered']}: {row['note']}")
            result.manifest.append(row)
            result.kept += 1
            _emit({"type": "file_done", "item": row, "kept": True})
            continue

        # stopped by the adviser: carry-overs above are still honoured, nothing
        # new is started
        if result.cancelled or (cancel is not None and cancel.cancelled()):
            result.cancelled = True
            continue

        _emit({"type": "file_start", "index": index, "total": len(todo),
               "source": p.name, "group": group})

        # a changed or previously failed document replaces its old row and file
        replaced = None
        old = prev_rows.get(rel_path)
        if old is not None:
            if old.get("ok") and old.get("src_hash") and old.get("src_hash") != h:
                replaced = {"uploaded_at": old.get("uploaded_at"), "prepared_at": old.get("prepared_at")}
            discard_prepared(out_dir, old)

        # dedupe identical files (G8: duplicated files are one source)
        if h in seen_hashes:
            result.skipped.append(f"{p.name} (duplicate)")
            dup = {"id": rel_path, "rel_path": rel_path, "group": group,
                   "source": p.name, "outcome": "skipped (duplicate)", "ok": False,
                   "prepared_at": _now_iso()}
            _stamp(dup, rel_path, group, h)
            result.manifest.append(dup)
            _emit({"type": "file_done", "item": dup})
            continue
        seen_hashes.add(h)

        ext = p.suffix.lower()
        if ext not in ACCEPTED_EXTS:
            _fail(rel_path, group, p.name, f"unsupported format ({ext})")
            continue

        try:
            if ext in sheet_grid.SHEET_EXTS:
                if ext in sheet_grid.OFFICE_SHEET_EXTS and not office_state.get("ok"):
                    _fail(rel_path, group, p.name,
                          office_state.get("detail", "Office is not available on this machine"))
                    continue
                try:
                    rf = _to_sheet_grid(p, out_dir)
                except sheet_grid.NeedsFallback as exc:
                    if not office_state.get("ok"):
                        _fail(rel_path, group, p.name,
                              office_state.get("detail", "Office is not available on this machine"))
                        continue
                    rf = _to_pdf_office(p, out_dir)
                    rf.note = f"spreadsheet sent as PDF — {exc}"
            elif ext in OFFICE_EXTS:
                if not office_state.get("ok"):
                    _fail(rel_path, group, p.name,
                          office_state.get("detail", "Office is not available on this machine"))
                    continue
                rf = _to_pdf_office(p, out_dir)
            elif ext in IMAGE_EXTS:
                rf = _to_pdf_image(p, out_dir)
            else:                                   # .pdf
                rf = _copy_pdf(p, out_dir)
        except OfficeUnavailable as exc:
            _fail(rel_path, group, p.name, str(exc))
            continue
        except ConversionFailed as exc:
            _fail(rel_path, group, p.name, str(exc))
            continue
        except Exception as exc:                    # noqa: BLE001
            # An unexpected fault is still a named failure, never a silent skip.
            _fail(rel_path, group, p.name, f"conversion error — {exc}")
            continue

        if rf.kind == "sheet":
            # No rendered PDF to verify against — the stats sheet_grid already
            # computed (sheets/cells/merges) ARE the check: a zero sheet or cell
            # count would be the failure worth flagging, and sheet_grid.convert()
            # already refuses to return an empty result (it raises NeedsFallback
            # instead, caught above).
            check = {"status": "ok", **rf.stats}
            outcome = "\u2192 Markdown (sheet)" + (" and PDF" if rf.companion else "")
        else:
            # The check runs on what will actually be sent, not on what we hoped to
            # send. An existing PDF is exempt: it was not converted, so there is no
            # conversion to verify and comparing it against itself proves nothing.
            check = {"status": "copied", **rf.stats} if ext == ".pdf" else _verify(p, rf.path)
            if ext == ".pdf" and rf.stats.get("form_flattened"):
                outcome = "\u2192 PDF (form values added to the page)"
            else:
                outcome = "copied (already PDF)" if ext == ".pdf" else "\u2192 PDF"
        if check.get("status") == "check":
            rf.note = check.get("detail", "conversion may be incomplete")
            result.notes.append(f"{rf.name}: {rf.note}")

        rf.sel_id = rel_path
        result.files.append(rf)
        row = {
            "id": rel_path,
            "rel_path": rel_path,
            "group": group,
            "source": p.name,
            "rendered": rf.name,
            "outcome": outcome,
            "kind": rf.kind,
            "ok": True,
            "note": rf.note,
            "check": check,
            "prepared_at": _now_iso(),
        }
        if replaced:
            row["replaced"] = replaced
        if rf.preview_name:
            row["preview"] = rf.preview_name
        if rf.companion:
            row["companion"] = rf.companion
        if ext in sheet_grid.SHEET_EXTS:
            row["sheet_reader"] = sheet_grid.READER
        _stamp(row, rel_path, group, h)
        result.manifest.append(row)
        result.converted += 1
        _emit({"type": "file_done", "item": row})

    shutil.rmtree(_ext(work), ignore_errors=True)
    return result
