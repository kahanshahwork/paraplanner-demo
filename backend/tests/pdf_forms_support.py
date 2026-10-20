"""
Fixture builder shared by the PDF-form suites: fillable PDFs made with pypdf
alone (no checked-in files, no reportlab, nothing from a client).

Not a test — imported by pdf_forms_test.py and extract_forms_e2e_test.py,
the same way test_activation_support.py is shared.
"""
from __future__ import annotations

from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject,
    NameObject, NumberObject, TextStringObject,
)

# ---------------------------------------------------------------- fixtures --
def _stream(writer, data: str, extra=None):
    s = DecodedStreamObject()
    s.set_data(data.encode("latin-1"))
    for k, v in (extra or {}).items():
        s[NameObject(k)] = v
    return writer._add_object(s)


def _font(writer):
    return writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))


def _appearance(writer, font, w, h, body: str, matrix=None):
    extra = {
        "/Type": NameObject("/XObject"), "/Subtype": NameObject("/Form"),
        "/BBox": ArrayObject([FloatObject(0), FloatObject(0), FloatObject(w), FloatObject(h)]),
        "/Resources": DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}),
    }
    if matrix:
        extra["/Matrix"] = ArrayObject([FloatObject(v) for v in matrix])
    return _stream(writer, body, extra)


def _rect(x1, y1, x2, y2):
    return ArrayObject([FloatObject(x1), FloatObject(y1), FloatObject(x2), FloatObject(y2)])


def make_form(path: Path, widgets, contents_as_list=False, link=False):
    """One 300x300 page, a printed label per widget, then the widgets.

    widgets: dicts with name, kind ("text"|"check"), rect, value/on, plus
    optional no_ap / hidden / matrix / shown (text drawn in the appearance).
    """
    w = PdfWriter()
    page = w.add_blank_page(width=300, height=300)
    font = _font(w)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    label = "".join(f"BT /F1 10 Tf 10 {int(sp['rect'][1])} Td ({sp['label']}) Tj ET\n"
                    for sp in widgets)
    if contents_as_list:
        page[NameObject("/Contents")] = ArrayObject([
            _stream(w, "0.5 g\n2 0 0 2 10 10 cm\n"), _stream(w, label)])   # leaves colour AND a scaled CTM set
    else:
        page[NameObject("/Contents")] = _stream(w, label)

    annots = ArrayObject()
    for sp in widgets:
        x1, y1, x2, y2 = sp["rect"]
        wd, ht = x2 - x1, y2 - y1
        a = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/T"): TextStringObject(sp["name"]),
            NameObject("/Rect"): _rect(x1, y1, x2, y2),
        })
        if sp["kind"] == "text":
            a[NameObject("/FT")] = NameObject("/Tx")
            if sp.get("value"):
                a[NameObject("/V")] = TextStringObject(sp["value"])
            if not sp.get("no_ap"):
                shown = sp.get("shown", sp.get("value") or "")
                body = f"BT /F1 10 Tf 2 3 Td ({shown}) Tj ET\n" if shown else "\n"
                a[NameObject("/AP")] = DictionaryObject({
                    NameObject("/N"): _appearance(w, font, wd, ht, body, sp.get("matrix"))})
        else:                                                  # checkbox
            a[NameObject("/FT")] = NameObject("/Btn")
            on = sp.get("on", False)
            a[NameObject("/AS")] = NameObject("/Yes" if on else "/Off")
            if on:
                a[NameObject("/V")] = NameObject("/Yes")
            a[NameObject("/AP")] = DictionaryObject({
                NameObject("/N"): DictionaryObject({
                    NameObject("/Off"): _appearance(w, font, wd, ht, "\n"),
                    NameObject("/Yes"): _appearance(
                        w, font, wd, ht, f"BT /F1 10 Tf 2 2 Td (X) Tj ET\n"),
                })})
        if sp.get("hidden"):
            a[NameObject("/F")] = NumberObject(2)
        annots.append(w._add_object(a))
    if link:
        annots.append(w._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Rect"): _rect(0, 0, 40, 10),
            NameObject("/Border"): ArrayObject([NumberObject(0)] * 3),
        })))
    page[NameObject("/Annots")] = annots
    w._root_object[NameObject("/AcroForm")] = DictionaryObject({
        NameObject("/Fields"): ArrayObject(list(annots))})
    with open(path, "wb") as fh:
        w.write(fh)
