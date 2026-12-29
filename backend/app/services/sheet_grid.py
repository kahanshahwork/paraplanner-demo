"""
Excel -> grid: a mechanical, position-preserving reading of a workbook.

WHAT THIS IS FOR
render_layer.py sends every document to the model as a PDF, read by a vision
model, because position carries meaning and a vision model is how position
was preserved. For Excel specifically that trade has a cost: Office's PDF
export only scales a sheet to fit the page WIDTH (office_converter.py never
autofits native .xlsx columns, only CSV/TSV), so a wide workbook is shrunk
into a wall of compressed digits before the model ever sees it — legible to
nobody, model included.

This module reads the workbook directly instead: cell by cell, straight from
the file, with the file's own stored facts (cell values, merges, number
formats) carried through untouched. No pixels, no vision call, no shrinking.

MECHANICAL, NOT INTERPRETIVE — THIS IS THE WHOLE POINT
This module makes NO judgement about the data. It does not decide which row
"is" a header, does not trim or skip leading blank rows or columns, does not
decide a table "really" starts somewhere. Every row from 1 to the sheet's
last used row, every column from 1 to the last used column, is carried
through — blank stays blank. The only things this module treats as special
are things the WORKBOOK ITSELF records as facts, not things this module
infers:
  * a merged range (ws.merged_cells.ranges) is a stored fact — the file says
    those cells are one — so the anchor's value is repeated across the span
    and every cell in it is tagged with the exact range, rather than being
    guessed at or left looking like independently blank/duplicate cells;
  * a cell's displayed text applies the cell's OWN stored number_format to
    its OWN stored value (e.g. 1234.5 under "#,##0" becomes "1,235") — this
    replays data already in the file, the same way Excel's grid does, and
    invents nothing.

WHY NOT A HEADER HEURISTIC (deliberately not borrowed from office_converter.py)
office_converter.py's _detect_header_rows exists to decide which rows repeat
on every PRINTED PAGE of a PDF export — a question this module has no
equivalent of, since a Markdown table has no pages. Importing that heuristic
here anyway, to decide what to bold or how to format row 1, would smuggle a
subjective judgement about the DATA into a module whose only job is to copy
it faithfully. It does not exist in this file on purpose.

CHARTS AND PICTURES
An earlier Markdown path read cell values only, so a pasted picture or chart
vanished while the manifest still said the conversion worked. Text cannot carry
them, so convert() names every sheet that has one (WorkbookGrid.media), the text
says so, and the caller (render_layer.py) sends the same workbook as a PDF as
well. The cells are never left to the PDF alone.

WHICH FILES
  * .xlsx .xlsm are read directly; .csv .tsv are read as text, every field kept
    as written.
  * .xls .xlsb .ods are first re-saved as .xlsx by Excel (render_layer.py).
  * Every sheet is read, hidden ones included and labelled.
  * A file openpyxl cannot open (corrupt, password-protected, a non-Excel file
    wearing an .xlsx extension), or one with no cell at all, raises
    NeedsFallback rather than guessing.
  * Formulas are read as their LAST CALCULATED value (load_workbook with
    data_only=True), never re-evaluated. A formula never calculated has no
    cached value and reads as blank.
  * Number-format rendering covers the common tokens (thousands separators,
    fixed decimals, percentages, literal prefix/suffix text, dates); an
    unrecognised format falls back to the plain stored number.
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json as _json
import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

# What this module reads itself, and what Excel re-saves as .xlsx for it first.
TEXT_EXTS = {".csv", ".tsv"}
GRID_EXTS = {".xlsx", ".xlsm"} | TEXT_EXTS
OFFICE_SHEET_EXTS = {".xls", ".xlsb", ".ods"}
SHEET_EXTS = GRID_EXTS | OFFICE_SHEET_EXTS
# Bumped when the reading changes, so a spreadsheet prepared before is read again.
READER = 2

# Parts of an .xlsx package that hold something a grid of text cannot.
_MEDIA_PART = re.compile(r"^xl/(media/|charts/|chartex|diagrams/|drawings/drawing\d*\.xml$)", re.I)


class NeedsFallback(Exception):
    """This file must go through the existing PDF+vision path instead. The
    message is always a stated, visible reason — the caller surfaces it as a
    manifest note, never a silent substitution."""


# --------------------------------------------------------------------- data ---
@dataclass
class GridCell:
    row: int                       # 1-indexed, Excel's own row numbering
    col: int                       # 1-indexed
    col_letter: str
    value: object                  # JSON-safe: str | int | float | bool | None
    display: str                   # text shown in both the Markdown and the preview
    merge_range: str | None = None  # e.g. "A1:H1" — set on every cell in the span
    merge_anchor: bool = False      # True only for the merge's top-left cell


@dataclass
class SheetGrid:
    name: str
    n_rows: int
    n_cols: int
    rows: list[list[GridCell]] = field(default_factory=list)
    merges: list[str] = field(default_factory=list)
    hidden: bool = False
    media: bool = False            # a chart or picture the grid cannot show


@dataclass
class WorkbookGrid:
    sheets: list[SheetGrid] = field(default_factory=list)
    media: list[str] = field(default_factory=list)   # where charts or pictures are


# ---------------------------------------------------------- number rendering ---
def _json_safe(value):
    if isinstance(value, (_dt.date, _dt.datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (int, float, str, bool)):
        return value
    return str(value)   # e.g. an openpyxl RichText or error value — stringify, never drop


def _round_half_up(magnitude, decimals: int, thousands: bool, percent: bool) -> str:
    """Round the way Excel does: on the number's own decimal text, an exact half
    going AWAY from zero (1234.5 under "#,##0" is "1,235"; 2.5 is "3"; 0.125 under
    "0.00" is "0.13"; 2.675 is "2.68").

    Python's own float formatting rounds the stored binary value half-to-even, so
    it shows 1,234 / 2 / 0.12 / 2.67 — a number a reader holding the workbook sees
    differently. Here the value's shortest round-trip text (repr) is the decimal
    Excel works from; a percentage shifts the decimal point on that text, so
    0.285 is exactly 28.5% and rounds to 29%, not 28.499999999999996.
    `magnitude` is never negative: the caller has already taken the sign."""
    d = Decimal(repr(magnitude)) if isinstance(magnitude, float) else Decimal(magnitude)
    if percent:
        d = d * 100
    d = d.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    return f"{d:,.{decimals}f}" if thousands else f"{d:.{decimals}f}"


def _format_value(value, number_format: str) -> str:
    """The text Excel would show for this cell: its own value under its own
    stored format. See the module docstring's "WHAT THIS DOES NOT HANDLE" for
    the tokens this does not cover."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (_dt.date, _dt.datetime)):
        if isinstance(value, _dt.datetime) and (value.hour or value.minute or value.second):
            return value.strftime("%Y-%m-%d %H:%M:%S")
        return value.strftime("%Y-%m-%d")
    if not isinstance(value, (int, float)):
        return str(value)

    fmt = (number_format or "General").strip()
    if fmt in ("General", "", "@"):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)

    # Up to four ;-separated sections: positive;negative;zero;text.
    sections = fmt.split(";")
    if value < 0 and len(sections) > 1:
        section, sign, magnitude = sections[1], "-", -value
    elif value == 0 and len(sections) > 2:
        section, sign, magnitude = sections[2], "", value
    else:
        section, sign, magnitude = sections[0], ("-" if value < 0 else ""), abs(value)

    # Bracketed directives ([$-409], [Red], [>=100], a locale/currency/colour
    # tag) are instructions to Excel's renderer, not display characters, and
    # some carry digits of their own (a locale id like "409") that would
    # otherwise be mistaken for part of the digit template below. Stripped
    # before any of the digit/decimal/thousands scanning.
    section = re.sub(r"\[[^\]]*\]", "", section)

    is_percent = "%" in section

    decimals = 0
    dec_match = re.search(r"\.([0#]+)", section)
    if dec_match:
        decimals = len(dec_match.group(1))
    has_thousands = bool(re.search(r"[#0],[#0]", section)) or "#,#" in section or "0,0" in section

    digit_positions = [i for i, c in enumerate(section) if c in "#0"]
    prefix = section[: digit_positions[0]] if digit_positions else ""
    suffix = section[digit_positions[-1] + 1 :] if digit_positions else ""
    prefix = prefix.replace('"', "")
    suffix = suffix.replace('"', "").replace("%", "")

    try:
        number_text = _round_half_up(magnitude, decimals, has_thousands, is_percent)
    except Exception:                                  # noqa: BLE001
        return str(value)

    text = f"{sign}{prefix}{number_text}{suffix}"
    if is_percent:
        text += "%"
    return text


def _safe_format(value, number_format) -> str:
    try:
        return _format_value(value, number_format)
    except Exception:                                  # noqa: BLE001
        # An unparseable format string is a formatting miss, not a reason to
        # lose the value — show the raw stored value instead of guessing.
        return "" if value is None else str(value)


# --------------------------------------------------------------- the reader ---
def _has_media(ws) -> bool:
    """True if this worksheet carries a picture or a chart.

    Checked against the worksheet object openpyxl already parsed (requires a
    full, non-read_only load — read_only mode does not parse drawings at all,
    which would make this check always say "no media" and silently reintroduce
    the exact bug this module exists to avoid).
    """
    try:
        if getattr(ws, "_images", None):
            return True
        if getattr(ws, "_charts", None):
            return True
    except Exception:                                  # noqa: BLE001
        return True   # an unreadable shape is safer treated as "has media"
    return False


def _build_sheet_grid(ws) -> SheetGrid:
    max_row = ws.max_row or 0
    max_col = ws.max_column or 0

    merge_map: dict[tuple[int, int], tuple[str, bool, object, str]] = {}
    merges: list[str] = []
    for mr in ws.merged_cells.ranges:
        range_str = str(mr)
        merges.append(range_str)
        anchor = ws.cell(row=mr.min_row, column=mr.min_col)
        anchor_value, anchor_fmt = anchor.value, anchor.number_format
        for r in range(mr.min_row, mr.max_row + 1):
            for c in range(mr.min_col, mr.max_col + 1):
                is_anchor = (r == mr.min_row and c == mr.min_col)
                merge_map[(r, c)] = (range_str, is_anchor, anchor_value, anchor_fmt)

    rows: list[list[GridCell]] = []
    for r in range(1, max_row + 1):
        row_cells: list[GridCell] = []
        for c in range(1, max_col + 1):
            if (r, c) in merge_map:
                range_str, is_anchor, value, number_format = merge_map[(r, c)]
            else:
                cell = ws.cell(row=r, column=c)
                range_str, is_anchor, value, number_format = None, False, cell.value, cell.number_format
            row_cells.append(GridCell(
                row=r, col=c, col_letter=get_column_letter(c),
                value=_json_safe(value), display=_safe_format(value, number_format),
                merge_range=range_str, merge_anchor=is_anchor,
            ))
        rows.append(row_cells)

    return _trimmed(ws.title, rows, merges)


def _trimmed(name: str, rows: list[list[GridCell]], merges: list[str]) -> SheetGrid:
    """Up to the last cell that holds something. Formatting alone can stretch a
    sheet to a million empty rows; blank cells after the last value say nothing.
    Leading and inner blanks stay, so every row and column keeps its number."""
    last_row = last_col = 0
    for r, row in enumerate(rows, 1):
        for c, cell in enumerate(row, 1):
            if cell.value not in (None, ""):
                last_row, last_col = r, max(last_col, c)
    rows = [row[:last_col] for row in rows[:last_row]]
    return SheetGrid(name=name, n_rows=last_row, n_cols=last_col, rows=rows, merges=merges)


def _read_delimited(src: Path) -> WorkbookGrid:
    data = src.read_bytes()
    encodings = ("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252", "latin-1")
    for enc in encodings:
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise NeedsFallback("the file's text encoding could not be read")
    delimiter = "\t"
    if src.suffix.lower() == ".csv":
        try:
            delimiter = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    try:
        lines = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except csv.Error as exc:
        raise NeedsFallback(f"could not be read as a table — {exc}") from exc
    width = max((len(x) for x in lines), default=0)
    rows = [[GridCell(row=r, col=c, col_letter=get_column_letter(c), value=v, display=v)
             for c, v in enumerate(line + [""] * (width - len(line)), 1)]
            for r, line in enumerate(lines, 1)]
    sheet = _trimmed(src.stem, rows, [])
    if not sheet.n_rows:
        raise NeedsFallback("the file holds no values")
    return WorkbookGrid(sheets=[sheet])


def _media_parts(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return any(_MEDIA_PART.match(n) for n in z.namelist())
    except zipfile.BadZipFile:
        return False


def _canonical_zip_bytes(src: Path) -> bytes | None:
    """A copy of src's zip with member names corrected to match what
    [Content_Types].xml itself declares them to be, or None if nothing
    needed fixing.

    SOME SPREADSHEET-GENERATING TOOLS — not Excel itself; an actuarial or
    reporting tool going by the files this was built against — write their
    OOXML zip with member names in the wrong case: "[content_types].xml"
    instead of the OPC-mandated "[Content_Types].xml", "xl/sharedstrings.xml"
    instead of "xl/sharedStrings.xml". A case-insensitive unzip tool (or
    Excel itself) never notices. openpyxl's lookups are exact-case and raise
    a flat KeyError, which with no handling here would route a perfectly
    good, non-media-bearing workbook through the fallback PDF path for a
    reason that has nothing to do with why that path exists.

    The fix is grounded in the package's OWN declaration rather than a
    maintained list of "known" correct names: [Content_Types].xml is the one
    part name the OPC spec fixes absolutely (so it is always safe to find
    case-insensitively), and it declares the exact-cased PartName of every
    other part in the package. Every zip member is renamed to the name
    Content_Types says it has; anything Content_Types does not mention is
    left exactly as found rather than guessed at.
    """
    with zipfile.ZipFile(src) as zin:
        names = zin.namelist()
        ct_name = next((n for n in names if n.lower() == "[content_types].xml"), None)
        if ct_name is None:
            return None    # not a package shape this can repair

        ct_xml = zin.read(ct_name).decode("utf-8", errors="replace")
        declared = re.findall(r'PartName="(/[^"]+)"', ct_xml)
        by_lower = {d.lower().lstrip("/"): d.lstrip("/") for d in declared}
        by_lower["[content_types].xml"] = "[Content_Types].xml"

        rename = {n: by_lower[n.lower()] for n in names
                  if n.lower() in by_lower and by_lower[n.lower()] != n}
        if not rename:
            return None    # already canonical — nothing to do

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                zout.writestr(rename.get(item.filename, item.filename), zin.read(item.filename))
        return buf.getvalue()


def convert(src: Path) -> WorkbookGrid:
    """Read src into a WorkbookGrid, or raise NeedsFallback.

    Full (non-read_only) parse — load_workbook's read_only mode skips merged
    cells and drawings, both of which this module must see to behave
    correctly, so it is never used here regardless of file size.

    Tries the file as-is first (the overwhelming majority of genuine Excel
    exports need nothing else). Only on failure does it attempt the zip-
    casing repair above and retry once; a file that fails both ways raises
    NeedsFallback with the ORIGINAL error, since the repair is a recovery
    attempt, not the primary diagnosis.
    """
    if src.suffix.lower() in TEXT_EXTS:
        return _read_delimited(src)
    try:
        wb = load_workbook(src, data_only=True, read_only=False)
    except Exception as exc:                          # noqa: BLE001
        try:
            fixed = _canonical_zip_bytes(src)
        except Exception:                              # noqa: BLE001
            fixed = None
        if fixed is None:
            raise NeedsFallback(f"could not be opened as an Excel workbook — {exc}") from exc
        try:
            wb = load_workbook(io.BytesIO(fixed), data_only=True, read_only=False)
        except Exception:                              # noqa: BLE001
            raise NeedsFallback(f"could not be opened as an Excel workbook — {exc}") from exc

    sheets: list[SheetGrid] = []
    media: list[str] = []
    try:
        for ws in wb.worksheets:
            grid = _build_sheet_grid(ws)
            grid.hidden = ws.sheet_state != "visible"
            grid.media = _has_media(ws)
            if grid.media:
                media.append(ws.title)
            # A sheet that is nothing but a picture or chart has no values; it is
            # still listed, so the text says it exists.
            if grid.n_rows or grid.media:
                sheets.append(grid)
        media += [cs.title for cs in wb.chartsheets]
    finally:
        wb.close()

    # openpyxl drops some chart kinds and shapes without a word, so the package
    # itself is asked as well.
    if not media and _media_parts(src.read_bytes()):
        media.append("a drawing in this workbook")
    if not any(s.n_rows for s in sheets):
        raise NeedsFallback("no sheet holds a value that can be written as text")
    return WorkbookGrid(sheets=sheets, media=media)


# --------------------------------------------------------- shared rendering ---
LEGEND_TEMPLATE = (
    "The following is the exact content of every sheet in the Excel workbook "
    '"{name}", converted mechanically, cell by cell — nothing summarised, '
    "reordered or interpreted. Columns are labelled by their spreadsheet "
    "column letter (A, B, C, ...) and rows by their row number, exactly as "
    "in Excel. A blank table cell means that spreadsheet cell was empty in "
    "the source. A cell tagged [merged X:Y] is one Excel visually joins into "
    "a single cell across that range; its value is repeated in every cell of "
    "that range because that is what the merge means, not because it was "
    "entered more than once."
)


def _cell_text(cell: GridCell) -> str:
    text = cell.display
    if cell.merge_range:
        tag = f"[merged {cell.merge_range}]"
        text = f"{text} {tag}" if text else tag
    # Markdown pipe-table escaping only — the underlying stored text is
    # untouched; this is a rendering concern, not a data one.
    return text.replace("|", "\\|").replace("\n", " ")


def to_markdown(wb: WorkbookGrid, workbook_name: str) -> str:
    """The text sent to the model. Built from the same per-cell text function
    the preview JSON uses (see to_preview_json), so the two can never drift."""
    parts = [LEGEND_TEMPLATE.format(name=workbook_name), ""]
    for sheet in wb.sheets:
        hidden = "  [hidden in the workbook]" if sheet.hidden else ""
        parts.append(f"## Sheet: {sheet.name}  ({sheet.n_rows} rows x {sheet.n_cols} columns){hidden}")
        parts.append("")
        if sheet.media:
            parts.append("This sheet also holds a chart or picture, which this text cannot show.")
            parts.append("")
        header = ["Row"] + [get_column_letter(c) for c in range(1, sheet.n_cols + 1)]
        parts.append("| " + " | ".join(header) + " |")
        parts.append("|" + "|".join(["---"] * len(header)) + "|")
        for row in sheet.rows:
            cells = [str(row[0].row)] + [_cell_text(c) for c in row]
            parts.append("| " + " | ".join(cells) + " |")
        parts.append("")
    return "\n".join(parts)


def to_preview_json(wb: WorkbookGrid, workbook_name: str) -> dict:
    """The structural preview. Every cell's text is produced by the exact same
    _cell_text() call as to_markdown, so what the paraplanner sees in the
    sheet-by-sheet table is, cell for cell, what the model is sent — never a
    separately-written 'pretty' reconstruction that could silently disagree."""
    return {
        "workbook": workbook_name,
        "legend": LEGEND_TEMPLATE.format(name=workbook_name),
        "media": wb.media,
        "sheets": [
            {
                "name": s.name,
                "n_rows": s.n_rows,
                "n_cols": s.n_cols,
                "col_letters": [get_column_letter(c) for c in range(1, s.n_cols + 1)],
                "merges": s.merges,
                "hidden": s.hidden,
                "rows": [
                    {"row": r[0].row, "cells": [_cell_text(c) for c in r]}
                    for r in s.rows
                ],
            }
            for s in wb.sheets
        ],
    }


def convert_to_sheet_files(src: Path, dest_md: Path, dest_json: Path, name: str = "") -> dict:
    """Write dest_md (sent to the model) and dest_json (the preview, read back
    verbatim by the preview endpoint — never regenerated at preview time) in
    one pass from one WorkbookGrid. Returns stats for the manifest row, with
    "media" naming where charts or pictures are. `name` is the workbook's own
    name when src is a re-saved copy. Raises NeedsFallback.
    """
    wb = convert(src)
    workbook_name = name or src.name
    dest_md.write_text(to_markdown(wb, workbook_name), encoding="utf-8")
    dest_json.write_text(
        _json.dumps(to_preview_json(wb, workbook_name), ensure_ascii=False),
        encoding="utf-8",
    )
    return {
        "sheets": len(wb.sheets),
        "hidden": sum(1 for s in wb.sheets if s.hidden),
        "cells": sum(s.n_rows * s.n_cols for s in wb.sheets),
        "merges": sum(len(s.merges) for s in wb.sheets),
        "media": wb.media,
    }
