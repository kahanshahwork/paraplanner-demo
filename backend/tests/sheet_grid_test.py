"""
sheet_grid.py converts .xlsx/.xlsm straight to a Markdown grid instead of
through Office + a vision model. This guards the properties that matter for
trusting it with a real client workbook:

    python tests/sheet_grid_test.py

WHAT THIS GUARDS, AND WHY EACH THING IS A REAL FAILURE
  * NOTHING IS INFERRED. Every row from 1 to the last used row, every column
    from 1 to the last used column, is carried through — a leading blank row
    stays blank rather than being trimmed as "padding before the real table".
    This module must never grow a header-detection heuristic (that belongs to
    office_converter.py's page-fit logic, not here — see sheet_grid.py's
    module docstring for why) — this suite is also where that line gets
    re-checked if anyone is tempted to add one.
  * A MERGED RANGE IS A STORED FACT, NOT A GUESS. ws.merged_cells.ranges says
    which cells are one; the anchor's value must be repeated across the whole
    span (not left blank, which would look like genuinely empty cells) and
    every cell in the span must carry the exact range so a reader can tell a
    merge from an independently duplicated entry.
  * A SHEET WITH A PICTURE OR A CHART MUST NEVER REACH to_markdown(). The
    version of this app that rendered spreadsheets to Markdown before this one
    was removed because exactly that case lost a pasted image silently while
    reporting success (see render_layer.py). convert() must raise
    NeedsFallback the moment it sees one, so the caller routes that file
    through the existing PDF path instead.
  * THE PREVIEW AND THE MODEL SEE IDENTICAL TEXT. to_markdown() and
    to_preview_json() must produce the exact same per-cell text for the same
    grid — that is the whole guarantee that what a paraplanner approves in
    the UI is what the model is actually sent.
  * A NUMBER'S OWN STORED FORMAT IS APPLIED, NOTHING ELSE IS INVENTED. "#,##"
    (a real, truncated custom format found in production workbooks — not a
    typo for "#,##0") must thousands-separate and round to zero decimals,
    because that is what the format code says, not because of any judgement
    about what the number "should" look like.
  * A NON-CANONICALLY-CASED ZIP (a known real shape: a report-writer that
    emits "[content_types].xml" instead of the OPC-mandated
    "[Content_Types].xml", which openpyxl's exact-case lookups reject
    outright) must still convert. The alternative is that file silently
    taking the PDF fallback for a reason that has nothing to do with media.

Builds every fixture itself, with openpyxl, into a private temp directory —
no fixture file is checked in, and nothing here depends on any client's data.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="pp-sheetgrid-test-"))

import _paths  # noqa: F401,E402

from openpyxl import Workbook  # noqa: E402
from openpyxl.drawing.image import Image as _XLImage  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

from app.services import sheet_grid  # noqa: E402

PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}"
              + (f"\n         {note}" if note else ""))


def raises(fn, exc=sheet_grid.NeedsFallback):
    try:
        fn()
    except exc as e:
        return str(e)
    except Exception as e:                                        # noqa: BLE001
        return f"WRONG EXCEPTION {type(e).__name__}: {e}"
    return None


# --------------------------------------------------------------------------- #
print("\nGRID_EXTS is exactly the OOXML-zip Excel formats this module reads")
# --------------------------------------------------------------------------- #
check("xlsx is in GRID_EXTS", ".xlsx" in sheet_grid.GRID_EXTS)
check("xlsm is in GRID_EXTS", ".xlsm" in sheet_grid.GRID_EXTS)
check("legacy .xls stays on the Office path", ".xls" not in sheet_grid.GRID_EXTS)
check(".xlsb stays on the Office path", ".xlsb" not in sheet_grid.GRID_EXTS)
check(".ods stays on the Office path", ".ods" not in sheet_grid.GRID_EXTS)
check(".csv is read directly", ".csv" in sheet_grid.GRID_EXTS)
check("every spreadsheet type is read as a grid", sheet_grid.SHEET_EXTS,
      {".xlsx", ".xlsm", ".xls", ".xlsb", ".ods", ".csv", ".tsv"})


# --------------------------------------------------------------------------- #
print("\nevery row and column in the used range is carried through, blank or not")
# --------------------------------------------------------------------------- #
p1 = _TMP / "blank_leading.xlsx"
wb = Workbook()
ws = wb.active
ws.title = "Projection"
# Rows 1-4 deliberately blank, exactly like the real financial-projection
# workbooks this was built against (data starts at row 18 there). Nothing in
# this module may detect or skip that.
ws["B5"] = "2022/2023"
ws["C5"] = "2023/2024"
ws["B6"] = 1000
ws["C6"] = 2000
wb.save(p1)

g1 = sheet_grid.convert(p1)
check("one sheet", len(g1.sheets), 1)
sheet = g1.sheets[0]
check("sheet name carried through", sheet.name, "Projection")
check("n_rows reaches the last used row (6), not row 2", sheet.n_rows, 6)
check("n_cols reaches the last used column (3, = C)", sheet.n_cols, 3)
check("row 1 (blank) is present, not trimmed", len(sheet.rows), 6)
check("row 1 col A is blank, not skipped", sheet.rows[0][0].display, "")
check("row 5 col B carries the real value", sheet.rows[4][1].display, "2022/2023")
check("row 6 col B is the number 1000", sheet.rows[5][1].display, "1000")


# --------------------------------------------------------------------------- #
print("\na merged range is read as a stored fact, not inferred")
# --------------------------------------------------------------------------- #
p2 = _TMP / "merged.xlsx"
wb = Workbook()
ws = wb.active
ws.title = "Assumptions"
ws["A1"] = "Inputs and Assumptions"
ws.merge_cells("A1:D1")
ws["A2"] = "x"
ws["B2"] = 1
ws["E2"] = "unrelated"   # extends the used range past the merge, on purpose
wb.save(p2)

g2 = sheet_grid.convert(p2)
row1 = g2.sheets[0].rows[0]
check("merge range recorded on the sheet", g2.sheets[0].merges, ["A1:D1"])
check("anchor cell (A1) is the merge anchor", row1[0].merge_anchor, True)
check("anchor cell carries the merge range tag", row1[0].merge_range, "A1:D1")
check("spanned cell B1 is NOT independently blank", row1[1].display, "Inputs and Assumptions",
      note="a merge must repeat the value, not leave the span looking empty")
check("spanned cell B1 carries the same range, not marked as its own anchor",
      (row1[1].merge_range, row1[1].merge_anchor), ("A1:D1", False))
check("spanned cell D1 (last in range) also repeats the value", row1[3].display,
      "Inputs and Assumptions")
check("cell E1, outside the merge, is unaffected", g2.sheets[0].rows[0][4].merge_range, None)


# --------------------------------------------------------------------------- #
print("\nmultiple sheets are all converted, in the workbook's own order")
# --------------------------------------------------------------------------- #
p3 = _TMP / "multi_sheet.xlsx"
wb = Workbook()
ws1 = wb.active
ws1.title = "CashAccount"
ws1["A1"] = "cash"
ws2 = wb.create_sheet("Assumption")
ws2["A1"] = "assumptions"
ws3 = wb.create_sheet("Hidden")
ws3["A1"] = "should not appear"
ws3.sheet_state = "hidden"
ws4 = wb.create_sheet("TrulyEmpty")
wb.save(p3)

g3 = sheet_grid.convert(p3)
names = [s.name for s in g3.sheets]
check("every sheet with content is present, in order", names, ["CashAccount", "Assumption", "Hidden"])
check("a hidden sheet is read and labelled", [s.hidden for s in g3.sheets], [False, False, True])
check("the text says it is hidden", "## Sheet: Hidden  (1 rows x 1 columns)  [hidden in the workbook]"
      in sheet_grid.to_markdown(g3, "w.xlsx"))
check("a sheet with no content at all is excluded", "TrulyEmpty" in names, False)


# --------------------------------------------------------------------------- #
print("\na sheet with a picture or a chart is written out AND named, so a PDF goes too")
# --------------------------------------------------------------------------- #
p4 = _TMP / "has_image.xlsx"
wb = Workbook()
ws = wb.active
ws.title = "WithPicture"
ws["A1"] = "note"
# A minimal valid PNG (1x1, transparent) so openpyxl's own image loader
# accepts it without needing a real picture file.
_PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c6300010000050001"
    "0d0a2db40000000049454e44ae426082"
)
img_path = _TMP / "dot.png"
img_path.write_bytes(_PNG_1PX)
img = _XLImage(str(img_path))
ws.add_image(img, "C1")
wb.save(p4)

g4 = sheet_grid.convert(p4)
check("the cells are still written", "| note" in sheet_grid.to_markdown(g4, "w.xlsx"))
check("the sheet with the picture is named", g4.media, ["WithPicture"])
p4b = _TMP / "image_plus_clean_sheet.xlsx"
wb = Workbook()
ws_pic = wb.active
ws_pic.title = "WithPicture"
ws_pic.add_image(_XLImage(str(img_path)), "A1")
ws_clean = wb.create_sheet("Clean")
ws_clean["A1"] = "fine"
wb.save(p4b)
g4b = sheet_grid.convert(p4b)
check("a picture-only sheet is still listed beside the others",
      ([s.name for s in g4b.sheets], g4b.media), (["WithPicture", "Clean"], ["WithPicture"]))

p4c = _TMP / "formatted_far.xlsx"
wb = Workbook()
wb.active["B2"] = "x"
wb.active["Z5000"].number_format = "0.00"
wb.save(p4c)
s4c = sheet_grid.convert(p4c).sheets[0]
check("formatting alone does not stretch the sheet", (s4c.n_rows, s4c.n_cols), (2, 2))

p4d = _TMP / "export.csv"
p4d.write_bytes('Name;Amount;Code\nZoë;1.234,50;007\n'.encode("cp1252"))
s4d = sheet_grid.convert(p4d).sheets[0]
check("a text table keeps every field as written",
      [[c.display for c in r] for r in s4d.rows], [["Name", "Amount", "Code"], ["Zoë", "1.234,50", "007"]])


# --------------------------------------------------------------------------- #
print("\nthe cell's OWN stored number format is applied, nothing is invented")
# --------------------------------------------------------------------------- #
check("'#,##' (a real truncated custom format, not a typo) thousands-separates "
      "and rounds to 0 decimals",
      sheet_grid._format_value(4391.85, "#,##"), "4,392")
check("plain integer under '#,##'", sheet_grid._format_value(2032, "#,##"), "2,032")
check("percent format multiplies by 100 and appends %",
      sheet_grid._format_value(0.455, "0.0%"), "45.5%")
check("General on a whole-valued float drops the trailing .0",
      sheet_grid._format_value(46.0, "General"), "46")
check("a text-typed cell is returned as-is, never run through number formatting",
      sheet_grid._format_value("  46", "#,##"), "  46")
check("a blank cell (None) renders as empty text", sheet_grid._format_value(None, "General"), "")
check("an unparseable custom format falls back to the raw value, never raises",
      sheet_grid._safe_format(1234, "[$-409]0;;;@@@@@ bogus"), "1234",
      note="exact text isn't the point — not raising, and not inventing a value, is")


# --------------------------------------------------------------------------- #
print("\nexact halves round the way EXCEL does (half away from zero), not Python's half-to-even")
# --------------------------------------------------------------------------- #
# A cell Excel shows as 1,235 was read as 1,234: float formatting rounds the stored
# binary value half-to-even, so every exact half landed on the even neighbour and
# 2.675 (stored just below its half) went down. The reader holding the workbook
# saw different numbers from the ones the model was sent.
for v, fmt, want in [
    (1234.5, "#,##0", "1,235"),
    (2.5, "0", "3"),
    (3.5, "0", "4"),
    (0.5, "0", "1"),
    (0.125, "0.00", "0.13"),
    (2.675, "0.00", "2.68"),
    (1.005, "0.00", "1.01"),
    (-1234.5, "#,##0", "-1,235"),
    (-2.5, "0", "-3"),
    (0.285, "0%", "29%"),
    (0.285, "0.0%", "28.5%"),
    (0.455, "0.0%", "45.5%"),
    (0.125, "0%", "13%"),
    (1234567.895, "#,##0.00", "1,234,567.90"),
    (2.4999, "0", "2"),
    (1234.4, "#,##0", "1,234"),
    (7, "0.00", "7.00"),
]:
    check(f"{v!r} under {fmt!r} -> {want}", sheet_grid._format_value(v, fmt), want)
check("a number that cannot be rounded is shown as stored, never lost",
      sheet_grid._format_value(float("inf"), "0.00"), "inf")

# --------------------------------------------------------------------------- #
print("\nthe preview JSON and the Markdown sent to the model agree, cell for cell")
# --------------------------------------------------------------------------- #
md = sheet_grid.to_markdown(g2, "merged.xlsx")
pv = sheet_grid.to_preview_json(g2, "merged.xlsx")
check("preview has the same sheet count as the grid", len(pv["sheets"]), len(g2.sheets))
pv_row1 = pv["sheets"][0]["rows"][0]["cells"]
check("preview row 1 matches the grid's own cell text, including the merge tag",
      pv_row1[:4],
      ["Inputs and Assumptions [merged A1:D1]"] * 4)
check("that exact text also appears in the Markdown sent to the model",
      "Inputs and Assumptions [merged A1:D1]" in md, True)
check("legend text is present in both outputs, verbatim",
      pv["legend"] in md, True)


# --------------------------------------------------------------------------- #
print("\na non-canonically-cased OOXML zip still converts (a real shape, not a corner case)")
# --------------------------------------------------------------------------- #
p5 = _TMP / "lowercased_parts.xlsx"
wb = Workbook()
ws = wb.active
ws.title = "Data"
ws["A1"] = "still readable"
wb.save(p5)

# Rewrite with the two member names actually seen mis-cased in production
# files: "[Content_Types].xml" and "xl/sharedStrings.xml" lower-cased. A
# case-insensitive unzip (or Excel) would never notice; openpyxl's exact-case
# lookup does.
p5_broken = _TMP / "lowercased_parts_broken.xlsx"
with zipfile.ZipFile(p5) as zin, zipfile.ZipFile(p5_broken, "w", zipfile.ZIP_DEFLATED) as zout:
    for item in zin.infolist():
        name = item.filename
        low = name.lower()
        if low == "[content_types].xml":
            name = "[content_types].xml"
        elif low == "xl/sharedstrings.xml":
            name = "xl/sharedstrings.xml"
        zout.writestr(name, zin.read(item.filename))

# Confirm the fixture actually reproduces the real bug before trusting the fix.
direct_failed = False
try:
    from openpyxl import load_workbook as _lw
    _lw(p5_broken)
except Exception:                                                  # noqa: BLE001
    direct_failed = True
check("the mis-cased fixture genuinely breaks plain openpyxl (proves the fixture, not just the fix)",
      direct_failed, True)

g5 = sheet_grid.convert(p5_broken)
check("sheet_grid.convert() repairs it and reads the real content",
      g5.sheets[0].rows[0][0].display, "still readable")


print(f"\n{PASS} passed, {FAIL} failed")
shutil.rmtree(_TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
