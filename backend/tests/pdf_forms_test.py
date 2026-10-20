"""
pdf_forms.py paints a fillable PDF's typed values onto the page before the
model reads it.

    python tests/pdf_forms_test.py

WHY THIS EXISTS. A fillable form keeps what was typed apart from the page's
own text. A reader that extracts text then hands a model loose "IV2: 10000"
pairs and no table around them, and the model either reports a full table as
empty or guesses which code belongs to which row — differently on every run.
Painting each field's own stored appearance at its own rectangle makes the
value part of the page, in its row, however the page is read.

WHAT THIS GUARDS
  * THE VALUE LANDS IN ITS ROW. Not "the text appears somewhere": it must sit
    inside the field's own rectangle, beside the label printed in that row.
    A wrong placement matrix would still pass a bare "text is present" check.
  * A TICKED BOX AND A BLANK BOX STAY DIFFERENT. The appearance drawn is the one
    for the field's CURRENT state, not the first one in the dictionary.
  * NOTHING IS LOST SILENTLY. A filled, visible field with nothing to draw makes
    flatten() REFUSE; render_layer then sends the original untouched and says
    so in the manifest. Removing the field after failing to draw it would delete
    the only copy of the value.
  * ONLY FILLED FORMS ARE TOUCHED. A PDF with no fields, and a blank form, are
    copied byte for byte — the long-standing rule for existing PDFs.
    So are an encrypted file and one pypdf cannot parse — silently, because
    nothing is known about them and a warning on every such PDF is just noise.
  * THE ORIGINAL IS NEVER MODIFIED, and a refused or failed flatten leaves no
    half-written file behind.
  * OTHER ANNOTATIONS SURVIVE (a link must not be removed along with the fields),
    and a page whose content is already a list of streams still works.

Every fixture is built here, with pypdf alone, in a private temp directory —
no fixture file is checked in and nothing depends on a client's data.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="pp-pdfforms-test-"))

import _paths  # noqa: F401,E402

from pypdf import PdfReader, PdfWriter  # noqa: E402

from app.services import pdf_forms, render_layer  # noqa: E402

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


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ---------------------------------------------------------------- fixtures --
from pdf_forms_support import make_form  # noqa: E402


def _mul(m, n):
    """Matrix product m x n for PDF [a b c d e f] matrices (apply m, then n)."""
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return [a1 * a2 + b1 * c2, a1 * b2 + b1 * d2,
            c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2]


def _apply(m, x, y):
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def painted(pdf: Path):
    """Everything the page content paints from a form XObject, derived
    INDEPENDENTLY of pdf_forms: walk the content operators, track q/Q/cm, and
    for each `Do` carry the appearance's BBox through its own /Matrix and the
    current CTM (ISO 32000-1, 8.10 and 12.5.5). Returns one dict per Do:
    box = the page-space rectangle it fills, texts = its drawn strings,
    origin = where its first text run starts, in page space.

    pypdf's own text visitor is NOT used for position: for text inside a form
    XObject it reports a stale matrix, which would test pypdf, not this module.
    """
    from pypdf.generic import ContentStream
    reader = PdfReader(str(pdf))
    page = reader.pages[0]
    xobjs = page["/Resources"]["/XObject"]
    ops = ContentStream(page.get_contents(), reader).operations
    ctm, stack, out = [1, 0, 0, 1, 0, 0], [], []
    for operands, op in ops:
        if op == b"q":
            stack.append(list(ctm))
        elif op == b"Q":
            ctm = stack.pop() if stack else [1, 0, 0, 1, 0, 0]
        elif op == b"cm":
            ctm = _mul([float(v) for v in operands], ctm)
        elif op == b"Do":
            x = xobjs[operands[0]].get_object()
            bbox = [float(v) for v in x["/BBox"]]
            fm = [float(v) for v in x["/Matrix"]] if "/Matrix" in x else [1, 0, 0, 1, 0, 0]
            full = _mul(fm, ctm)
            pts = [_apply(full, cx, cy) for cx, cy in
                   ((bbox[0], bbox[1]), (bbox[2], bbox[1]), (bbox[2], bbox[3]), (bbox[0], bbox[3]))]
            data = x.get_data().decode("latin-1")
            td = re.search(r"([-\d.]+) ([-\d.]+) Td", data)
            origin = _apply(full, float(td.group(1)), float(td.group(2))) if td else None
            out.append({"box": (min(p[0] for p in pts), min(p[1] for p in pts),
                                max(p[0] for p in pts), max(p[1] for p in pts)),
                        "texts": re.findall(r"\((.*?)\) Tj", data), "origin": origin})
    return out


def box_is(got, want, tol=0.01):
    return all(abs(g - w) <= tol for g, w in zip(got, want))


def inside(pt, rect):
    return pt is not None and rect[0] <= pt[0] <= rect[2] and rect[1] <= pt[1] <= rect[3]


def page_text(pdf: Path) -> str:
    return PdfReader(str(pdf)).pages[0].extract_text() or ""


def widget_count(pdf: Path) -> int:
    return sum(len(pdf_forms._widgets(p)) for p in PdfReader(str(pdf)).pages)


# --------------------------------------------------------------------------- #
print("\nthe value lands inside its own rectangle, in its own row")
# --------------------------------------------------------------------------- #
src = _TMP / "form.pdf"
make_form(src, [
    {"name": "IV2", "kind": "text", "label": "Household contents",
     "rect": (150, 200, 230, 214), "value": "10000", "shown": "10,000"},
    {"name": "MVINSIV2", "kind": "text", "label": "Motor vehicle",
     "rect": (150, 150, 230, 164), "value": "50000", "shown": "50,000"},
    {"name": "tick", "kind": "check", "label": "Unfamiliar",
     "rect": (150, 100, 164, 114), "on": True},
    {"name": "untick", "kind": "check", "label": "Good",
     "rect": (150, 60, 164, 74), "on": False},
    {"name": "blank", "kind": "text", "label": "Other",
     "rect": (150, 20, 230, 34)},
])
before = sha(src)
dest = _TMP / "flat.pdf"
stats = pdf_forms.flatten(src, dest)

check("a filled form is flattened", bool(stats and stats.get("form_flattened")))
check("the original file is untouched", sha(src), before)
check("no form fields remain", widget_count(dest), 0)
check("the AcroForm dictionary is gone",
      "/AcroForm" in PdfReader(str(dest)).trailer["/Root"], False)
check("same page count", len(PdfReader(str(dest)).pages), 1)

paint = painted(dest)
def find(text):
    return [p for p in paint if text in p["texts"]]

hh, mv, xs = find("10,000"), find("50,000"), find("X")
check("the household value is painted exactly once", len(hh), 1, note=str(paint))
check("the motor vehicle value is painted exactly once", len(mv), 1, note=str(paint))
check("10,000 fills EXACTLY its field's rectangle",
      bool(hh) and box_is(hh[0]["box"], (150, 200, 230, 214)), True, note=str(hh))
check("10,000 starts inside that rectangle, beside its own label",
      bool(hh) and inside(hh[0]["origin"], (150, 200, 230, 214)), True, note=str(hh))
check("50,000 fills ITS rectangle, not the other row's",
      bool(mv) and box_is(mv[0]["box"], (150, 150, 230, 164)), True, note=str(mv))
check("the value is real page text a reader can extract",
      "10,000" in page_text(dest) and "50,000" in page_text(dest), True)
check("the labels are still there",
      "Household contents" in page_text(dest) and "Motor vehicle" in page_text(dest), True)
check("the ticked box paints its X, once, in the TICKED box's rectangle",
      len(xs) == 1 and box_is(xs[0]["box"], (150, 100, 164, 114)), True, note=str(xs))
check("the unticked box paints no X",
      not any(box_is(p["box"], (150, 60, 164, 74)) and "X" in p["texts"] for p in paint), True)
check("stats count the fields", (stats["form_fields"], stats["form_filled"]), (5, 3))
check("stats report every typed value found in the page text",
      (stats["form_text_found"], stats["form_text_total"]), (2, 2))


# --------------------------------------------------------------------------- #
print("\na form's appearance matrix is honoured")
# --------------------------------------------------------------------------- #
src = _TMP / "matrix.pdf"
# Appearance authored upside-down-and-offset, the way some generators do it:
# a 90-degree rotation matrix. The viewer maps the transformed box onto /Rect.
make_form(src, [
    {"name": "M", "kind": "text", "label": "Rotated",
     "rect": (150, 200, 164, 280), "value": "7", "matrix": (0, 1, -1, 0, 0, 0)},
])
mdest = _TMP / "matrix_flat.pdf"
pdf_forms.flatten(src, mdest)
mp = [p for p in painted(mdest) if "7" in p["texts"]]
check("a rotated appearance's transformed box fills the field rectangle",
      len(mp) == 1 and box_is(mp[0]["box"], (150, 200, 164, 280)), True, note=str(mp))
check("its text starts inside the rectangle",
      len(mp) == 1 and inside(mp[0]["origin"], (150, 200, 164, 280)), True, note=str(mp))


# --------------------------------------------------------------------------- #
print("\nsomething that cannot be painted makes flatten REFUSE, never lose it")
# --------------------------------------------------------------------------- #
src = _TMP / "noap.pdf"
make_form(src, [
    {"name": "lost", "kind": "text", "label": "Value", "rect": (150, 200, 230, 214),
     "value": "12345", "no_ap": True},
])
nd = _TMP / "noap_flat.pdf"
try:
    pdf_forms.flatten(src, nd)
    refused = None
except pdf_forms.FlattenError as e:
    refused = str(e)
check("a filled field with no appearance is refused", refused is not None, True)
check("the refusal names the field", "lost" in (refused or ""), True, note=refused)
check("no half-written output was left behind",
      (not nd.exists()) and not Path(str(nd) + ".part").exists(), True)

src = _TMP / "hidden.pdf"
make_form(src, [
    {"name": "shown", "kind": "text", "label": "Shown", "rect": (150, 200, 230, 214),
     "value": "AAA"},
    {"name": "secret", "kind": "text", "label": "Hidden", "rect": (150, 150, 230, 164),
     "value": "ZZZ", "hidden": True},
])
hd = _TMP / "hidden_flat.pdf"
pdf_forms.flatten(src, hd)
htexts = [t for p in painted(hd) for t in p["texts"]]
check("a field the viewer hides is not painted", "ZZZ" in htexts, False, note=str(htexts))
check("a visible field alongside it still is", "AAA" in htexts, True, note=str(htexts))


# --------------------------------------------------------------------------- #
print("\nonly FILLED forms are rewritten")
# --------------------------------------------------------------------------- #
plain = _TMP / "plain.pdf"
w = PdfWriter()
w.add_blank_page(width=200, height=200)
with open(plain, "wb") as fh:
    w.write(fh)
check("a PDF with no fields: nothing to do", pdf_forms.flatten(plain, _TMP / "p1.pdf"), None)

blank = _TMP / "blank.pdf"
make_form(blank, [{"name": "e", "kind": "text", "label": "Empty", "rect": (150, 200, 230, 214)}])
check("a blank form: nothing to do", pdf_forms.flatten(blank, _TMP / "b1.pdf"), None)
check("nothing was written for either", (_TMP / "p1.pdf").exists() or (_TMP / "b1.pdf").exists(), False)


# --------------------------------------------------------------------------- #
print("\nlinks survive, and a page built from several content streams works")
# --------------------------------------------------------------------------- #
src = _TMP / "multi.pdf"
make_form(src, [
    {"name": "v", "kind": "text", "label": "Value", "rect": (150, 200, 230, 214), "value": "42"},
], contents_as_list=True, link=True)
md = _TMP / "multi_flat.pdf"
pdf_forms.flatten(src, md)
annots = [a.get_object() for a in PdfReader(str(md)).pages[0].get("/Annots", [])]
check("the link annotation is kept", [a.get("/Subtype") for a in annots], ["/Link"])
mm = [p for p in painted(md) if "42" in p["texts"]]
check("a value on a multi-stream page fills its rectangle",
      len(mm) == 1 and box_is(mm[0]["box"], (150, 200, 230, 214)), True, note=str(mm))


# --------------------------------------------------------------------------- #
print("\nrender_layer: flattened when safe, original sent and SAID so when not")
# --------------------------------------------------------------------------- #
out = _TMP / "out"
out.mkdir()
form_src = _TMP / "form.pdf"
rf = render_layer._copy_pdf(form_src, out)
check("a filled form goes through flatten", rf.stats.get("form_flattened"), True)
check("what is sent has no fields", widget_count(rf.path), 0)
check("the note is empty when all went well", rf.note, "")

rf2 = render_layer._copy_pdf(_TMP / "plain.pdf", out)
check("an ordinary PDF is still a byte-for-byte copy", sha(rf2.path), sha(_TMP / "plain.pdf"))
check("and carries no form stats", rf2.stats, {})

rf3 = render_layer._copy_pdf(_TMP / "blank.pdf", out)
check("a blank form is a byte-for-byte copy", sha(rf3.path), sha(_TMP / "blank.pdf"))

rf4 = render_layer._copy_pdf(_TMP / "noap.pdf", out)
check("a refused form: the ORIGINAL is what is sent",
      sha(rf4.path), sha(_TMP / "noap.pdf"))
check("and the manifest note says so, with the reason",
      "original sent as is" in rf4.note and "lost" in rf4.note, True, note=rf4.note)
check("no .part file lingers in the output folder",
      [p.name for p in out.iterdir() if p.name.endswith(".part")], [])


# --------------------------------------------------------------------------- #
print("\nwhat cannot be opened is left alone, WITHOUT a warning")
# --------------------------------------------------------------------------- #
# A note on every PDF this code cannot parse would be noise about files that
# were never its business: nothing is known about whether they hold a form, and
# they go on exactly as before. A note is for a file KNOWN to hold filled fields.
enc = _TMP / "encrypted.pdf"
_w = PdfWriter(clone_from=PdfReader(str(_TMP / "form.pdf")))
_w.encrypt(user_password="secret", algorithm="AES-128")
with open(enc, "wb") as fh:
    _w.write(fh)
check("an encrypted form is not flattened (and its restrictions are not stripped)",
      pdf_forms.flatten(enc, _TMP / "e1.pdf"), None)
rf5 = render_layer._copy_pdf(enc, out)
check("it is sent byte for byte", sha(rf5.path), sha(enc))
check("with no note", rf5.note, "")

junk = _TMP / "junk.pdf"
junk.write_bytes(b"%PDF-1.4\nthis is not really a pdf at all\n")
check("an unparseable file is not flattened", pdf_forms.flatten(junk, _TMP / "j1.pdf"), None)
rf6 = render_layer._copy_pdf(junk, out)
check("it is sent byte for byte", sha(rf6.path), sha(junk))
check("with no note", rf6.note, "")

_saved = pdf_forms._HAVE_PYPDF
pdf_forms._HAVE_PYPDF = False
try:
    check("without pypdf the step quietly stands down",
          pdf_forms.flatten(_TMP / "form.pdf", _TMP / "n1.pdf"), None)
finally:
    pdf_forms._HAVE_PYPDF = _saved

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
