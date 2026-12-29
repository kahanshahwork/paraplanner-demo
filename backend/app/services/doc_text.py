"""
The text of one uploaded document, with its page or section structure kept.

WHY NOT THE PREPARE STEP. Reading client documents for the fact picture converts them
with Microsoft Office first. A compliance review only needs the words and where they
sit, and it is often run on one finished document, so this reads them directly: no
Office, no waiting, the same answer on every machine.

WHAT CANNOT BE READ IS SAID. A page with no text (a scan) is reported as `scanned`, so
the caller can send the page itself, and never passes for an empty page. A file that
cannot be read at all raises Unreadable with a sentence for the person.

SAFETY. Files are untrusted. Word files are opened only as a zip, with limits on size,
and refused if their XML declares a doctype. Nothing is executed or fetched.
"""
from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import tempfile
import zipfile
from pathlib import Path

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_BYTES = 60 * 1024 * 1024
MAX_XML = 40 * 1024 * 1024
TEXT_TYPES = {".txt", ".md", ".csv"}
SHEET_TYPES = {".xlsx", ".xlsm", ".xls", ".xlsb", ".ods"}
TEXT_TYPES = TEXT_TYPES | {".tsv"}
READABLE = {".pdf", ".docx"} | SHEET_TYPES | TEXT_TYPES


class Unreadable(ValueError):
    """The message is shown to the person, so it says what to do."""


def _xml(zf: zipfile.ZipFile, name: str):
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XML:
        raise Unreadable("This Word file is too large to read. Save it as a PDF and add that instead.")
    data = zf.read(name)
    if b"<!DOCTYPE" in data[:4096] or b"<!ENTITY" in data:
        raise Unreadable("This Word file is not in a form that can be read safely. Save it again from Word.")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise Unreadable("This Word file is damaged. Open it in Word, save it again and add the new copy.") from exc


def _para(p) -> str:
    """A paragraph as it reads now: insertions counted, tracked deletions left out."""
    out = []
    for el in p.iter():
        if el.tag == W + "t":
            out.append(el.text or "")
        elif el.tag == W + "tab":
            out.append("\t")
        elif el.tag in (W + "br", W + "cr"):
            out.append("\n")
        elif el.tag == W + "footnoteReference":
            out.append(f"[note {el.get(W + 'id')}]")
    text = "".join(out).strip()
    style = p.find(f"{W}pPr/{W}pStyle")
    m = re.fullmatch(r"(?:Heading|heading)\s*([1-6])", (style.get(W + "val") or "") if style is not None else "")
    if text and m:
        return "#" * int(m.group(1)) + " " + text
    if text and p.find(f"{W}pPr/{W}numPr") is not None:
        return "- " + text
    return text


def _blocks(parent) -> list[str]:
    out = []
    for el in parent:
        if el.tag == W + "p":
            t = _para(el)
            if t:
                out.append(t)
        elif el.tag == W + "tbl":
            rows = []
            for tr in el.iter(W + "tr"):
                cells = [" ".join(_blocks(tc)).replace("\n", " ").replace("|", "/") for tc in tr.findall(W + "tc")]
                rows.append("| " + " | ".join(cells) + " |")
            if rows:
                out.append("\n".join(rows))
        elif el.tag in (W + "sdt", W + "sdtContent", W + "ins", W + "smartTag"):
            out += _blocks(el)
    return out


def _docx(data: bytes) -> str:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        doc = _xml(zf, "word/document.xml")
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise Unreadable("This is not a Word document that can be opened. If it has a password, remove it first.") from exc
    body = doc.find(W + "body") if doc is not None else None
    if body is None:
        raise Unreadable("This is not a Word document that can be opened.")
    parts = _blocks(body)
    # A warning kept in a header, footer or footnote is still in the document.
    extra = []
    for name in sorted(zf.namelist()):
        m = re.fullmatch(r"word/(header|footer)\d*\.xml", name)
        if m:
            root = _xml(zf, name)
            t = " ".join(_blocks(root)) if root is not None else ""
            line = f"[page {m.group(1)}] {t}"
            if t and line not in extra:
                extra.append(line)
    notes = _xml(zf, "word/footnotes.xml")
    if notes is not None:
        for n in notes.findall(W + "footnote"):
            t = " ".join(_blocks(n))
            if t:
                extra.append(f"[note {n.get(W + 'id')}] {t}")
    return "\n\n".join(parts + extra)


def _pdf(data: bytes) -> tuple[str, int, list[int]]:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise Unreadable("This PDF has a password. Remove the password and add it again.")
        out, scanned = [], []
        for i, page in enumerate(reader.pages, 1):
            try:
                text = (page.extract_text() or "").strip()
            except Exception:                                  # noqa: BLE001 - one bad page, not the file
                text = ""
            if len(text) < 12:
                scanned.append(i)
            out.append(f"[page {i}]\n{text or '(no text on this page)'}")
        return "\n\n".join(out), len(reader.pages), scanned
    except Unreadable:
        raise
    except Exception as exc:                                   # noqa: BLE001
        raise Unreadable("This PDF could not be opened. Open it, save a new copy and add that.") from exc


def _workbook(path: Path, charts_ok: bool) -> dict:
    """Every sheet of a workbook as text. `media` says where it holds charts or
    pictures; a caller that cannot send them as well (charts_ok False) refuses."""
    from app.services import office_bridge, sheet_grid
    failed = Unreadable("This workbook could not be read. Save it as a PDF and add that instead.")
    try:
        if path.suffix.lower() in sheet_grid.OFFICE_SHEET_EXTS:
            with tempfile.TemporaryDirectory(prefix="xlsx_") as tmp:
                saved = Path(tmp) / "book.xlsx"
                office_bridge.convert_to_xlsx(path, saved)
                wb = sheet_grid.convert(saved)
        else:
            wb = sheet_grid.convert(path)
        text = sheet_grid.to_markdown(wb, path.name)
    except Exception as exc:                                   # noqa: BLE001
        raise failed from exc
    if wb.media and not charts_ok:
        raise Unreadable("This workbook has charts or pictures that cannot be read here. "
                         "Save it as a PDF and add that instead.")
    return {"text": text, "pages": None, "scanned": [], "media": wb.media}


def read(path: Path, charts_ok: bool = False) -> dict:
    """→ {"text", "pages" (PDF only), "scanned": [page numbers with no text]}"""
    ext = path.suffix.lower()
    if ext not in READABLE:
        raise Unreadable("This type of file cannot be read here. Use Word (.docx), PDF, Excel or text.")
    if path.stat().st_size > MAX_BYTES:
        raise Unreadable("This file is over 60 MB. Save a smaller copy and add that.")
    if ext in SHEET_TYPES:
        return _workbook(path, charts_ok)
    data = path.read_bytes()
    if ext == ".pdf":
        text, pages, scanned = _pdf(data)
        if not pages:
            raise Unreadable("This PDF has no pages.")
        return {"text": text, "pages": pages, "scanned": scanned}
    if ext == ".docx":
        text = _docx(data)
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
    if not text.strip():
        raise Unreadable("There is no text in this document.")
    return {"text": text, "pages": None, "scanned": []}
