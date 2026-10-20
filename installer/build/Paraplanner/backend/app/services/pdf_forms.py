"""
Fillable PDF forms: put the typed values ON the page before the model reads it.

WHAT WENT WRONG WITHOUT THIS
A fillable PDF keeps what a person typed in a form field, separate from the
page's own text. Open it in any viewer and the page looks complete — "Household
contents · Kim · $10,000". But a reader that pulls text out of the file does not
see that row. It sees the printed labels, and then, somewhere else, a loose
list of `field-name: value` pairs where the names are whatever the form's
author typed: IV2, 1_14, MVINSIV2, CV2CV. Nothing says IV2 is "household
contents, insurable value". A model handed that has two bad choices: report the
table as empty (and the comprehension kit then correctly says "not held"
about a table that is full), or guess which code belongs to which row and
emit a pile of numbers it cannot place.

Which one it does varies run to run — that is the unpredictability a
paraplanner saw: the same documents and the same instructions producing 83
parameters one day and 150 the next, with whole tables skipped.

WHAT THIS DOES
It bakes each field's own drawn appearance into the page content at the field's
own position, then removes the now-redundant field. After that the page is an
ordinary page whose values sit in their rows, whichever way a reader looks at
it — as text or as a picture. Nothing is read, interpreted or guessed here: a
form field already stores a rectangle and the exact graphics that show its
value (ISO 32000-1, 12.5.5). This module only paints those graphics where the
rectangle says, which is also all a PDF viewer does when it prints the form.

NOT A DEFAULT, AND NEVER SILENT
render_layer copies an existing PDF byte for byte, and rightly: rewriting a
PDF can lose things. So this runs ONLY for a file that has at least one FILLED
form field, and it refuses — raising FlattenError, which makes the caller send
the original untouched and say so in the manifest — whenever it could lose
something:
  * a filled, visible field has no appearance to draw (it would vanish, and
    removing the field would then delete the only copy of the value);
  * the rewritten file does not read back with the same page count and no
    leftover fields.
A blank form is left alone: there is nothing to lose and nothing to gain.

WHAT IS LEFT ALONE WITHOUT COMMENT. A file this module cannot open, or that is
encrypted, is not rewritten and not remarked on: nothing is known about whether
it holds a form, it goes on exactly as it always did, and rewriting an
encrypted file would also strip the restrictions its owner set. A note is for
the case where the file is KNOWN to hold filled fields and could not be
flattened safely — never for every PDF this code cannot parse.

The original is never modified; the result is written beside it.
"""
from __future__ import annotations

import os
from pathlib import Path

# pypdf is a pinned requirement, but render_layer imports this module at start-up
# and elsewhere in that file pypdf is only ever imported lazily inside a try. A
# missing or broken install must cost this one optional step, never the whole
# application's ability to start — so the import is guarded and every entry point
# degrades to "leave the file alone".
try:
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import (
        ArrayObject,
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
        StreamObject,
    )
    _HAVE_PYPDF = True
except Exception:                                      # noqa: BLE001
    _HAVE_PYPDF = False

# Annotation flag bits (ISO 32000-1, table 165): 2 = Hidden, 6 = NoView.
_HIDDEN = 1 << 1
_NOVIEW = 1 << 5
# Button field flag: bit 17 is "pushbutton" — a click target, not a value.
_PUSHBUTTON = 1 << 16


class FlattenError(Exception):
    """Flattening was refused; the caller must use the original file."""


def _res(obj):
    return obj.get_object() if hasattr(obj, "get_object") else obj


def _chain(annot):
    """The widget and its /Parent field nodes, nearest first."""
    cur, hops = annot, 0
    while cur is not None and hops < 64:
        yield cur
        parent = cur.get("/Parent")
        cur = _res(parent) if parent is not None else None
        hops += 1


def _inherited(annot, key):
    for node in _chain(annot):
        if key in node:
            return _res(node[key])
    return None


def field_name(annot) -> str:
    parts = [str(_res(n["/T"])) for n in _chain(annot) if "/T" in n]
    return ".".join(reversed(parts))


def _appearance(annot):
    """The form XObject that shows this widget's CURRENT state, or None."""
    ap = _res(annot.get("/AP")) if "/AP" in annot else None
    if not isinstance(ap, DictionaryObject) or "/N" not in ap:
        return None
    n = _res(ap["/N"])
    if isinstance(n, StreamObject):
        return n
    if isinstance(n, DictionaryObject):          # one stream per state
        state = annot.get("/AS")
        if state is None:
            return None
        picked = n.get(state)
        picked = _res(picked) if picked is not None else None
        return picked if isinstance(picked, StreamObject) else None
    return None


def _is_filled(annot) -> bool:
    ftype = _inherited(annot, "/FT")
    if ftype == "/Btn":
        flags = _inherited(annot, "/Ff")
        if flags is not None and int(flags) & _PUSHBUTTON:
            return False
        state = annot.get("/AS")
        if state is not None:
            return str(state) != "/Off"
        value = _inherited(annot, "/V")
        return value is not None and str(value) not in ("/Off", "")
    value = _inherited(annot, "/V")
    if value is None:
        return False
    if isinstance(value, list):
        return len(value) > 0
    return str(value).strip() != ""


def _field_value(annot) -> str:
    if _inherited(annot, "/FT") == "/Btn":
        return str(annot.get("/AS") or _inherited(annot, "/V") or "")
    value = _inherited(annot, "/V")
    if isinstance(value, list):
        return "; ".join(str(_res(v)) for v in value)
    return "" if value is None else str(value)


def _widgets(page):
    annots = page.get("/Annots")
    annots = _res(annots) if annots is not None else None
    if not annots:
        return []
    out = []
    for ref in annots:
        a = _res(ref)
        if isinstance(a, DictionaryObject) and a.get("/Subtype") == "/Widget":
            out.append(a)
    return out


def _count(reader) -> tuple[int, int]:
    fields = filled = 0
    for page in reader.pages:
        for w in _widgets(page):
            fields += 1
            if _is_filled(w):
                filled += 1
    return fields, filled


def _open(pdf: Path):
    """A reader for `pdf`, or None when it cannot be read or is encrypted."""
    if not _HAVE_PYPDF:
        return None
    try:
        reader = PdfReader(str(pdf))
        return None if reader.is_encrypted else reader
    except Exception:                                  # noqa: BLE001
        return None


def inspect(pdf: Path) -> dict:
    """Cheap look at a PDF's form fields: {"fields", "filled"} (0, 0 if none)."""
    reader = _open(pdf)
    if reader is None:
        return {"fields": 0, "filled": 0}
    try:
        fields, filled = _count(reader)
    except Exception:                                  # noqa: BLE001
        return {"fields": 0, "filled": 0}
    return {"fields": fields, "filled": filled}


def _transform(m, x, y):
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def _placement(annot, appearance):
    """`cm` operands that put the appearance's box onto the widget's /Rect.

    ISO 32000-1, 12.5.5: the appearance's /BBox is carried through its own
    /Matrix, and the resulting box is scaled and moved to the annotation's
    /Rect. (The matrix itself is applied again by `Do`, so only the
    box-to-rect step is built here.)
    """
    bbox = [float(_res(v)) for v in _res(appearance.get("/BBox", [0, 0, 0, 0]))]
    matrix = appearance.get("/Matrix")
    m = [float(_res(v)) for v in _res(matrix)] if matrix is not None else [1, 0, 0, 1, 0, 0]
    xs, ys = [], []
    for cx, cy in ((bbox[0], bbox[1]), (bbox[2], bbox[1]), (bbox[2], bbox[3]), (bbox[0], bbox[3])):
        tx, ty = _transform(m, cx, cy)
        xs.append(tx)
        ys.append(ty)
    rect = [float(_res(v)) for v in _res(annot["/Rect"])]
    rx1, rx2 = sorted((rect[0], rect[2]))
    ry1, ry2 = sorted((rect[1], rect[3]))
    tw, th = max(xs) - min(xs), max(ys) - min(ys)
    if tw <= 0 or th <= 0 or rx2 - rx1 <= 0 or ry2 - ry1 <= 0:
        return None
    sx, sy = (rx2 - rx1) / tw, (ry2 - ry1) / th
    return sx, sy, rx1 - min(xs) * sx, ry1 - min(ys) * sy


def _add(writer, obj):
    # pypdf 5.1.0 (what the installer ships) only has the private name; later
    # releases add the public one.
    adder = getattr(writer, "add_object", None) or writer._add_object
    return adder(obj)


def _stream(writer, data: bytes):
    s = DecodedStreamObject()
    s.set_data(data)
    return _add(writer, s)


def _norm(text: str) -> str:
    return "".join(ch for ch in str(text).lower() if ch.isalnum())


def flatten(src: Path, dest: Path) -> dict | None:
    """Write `dest` = `src` with every form field painted onto its page.

    Returns None when there is nothing to do (no fields, or none filled): the
    caller then keeps the original. Returns the stats dict when it flattened.
    Raises FlattenError whenever it refuses; `dest` is not left behind.
    """
    reader = _open(src)
    if reader is None:
        return None                       # unreadable, encrypted, or no pypdf: leave it alone
    try:
        _, filled_widgets = _count(reader)
    except Exception:                                  # noqa: BLE001
        return None                       # cannot even list its fields: nothing is known
    if filled_widgets == 0:
        return None

    writer = PdfWriter(clone_from=reader)
    fields = filled = drawn = 0
    pending: list[tuple[int, str]] = []        # (page index, value) for the read-back
    counter = 0
    page_count = len(writer.pages)

    for pno, page in enumerate(writer.pages):
        widgets = _widgets(page)
        if not widgets:
            continue
        ops: list[str] = []
        xobjects: dict[str, object] = {}
        for w in widgets:
            fields += 1
            is_filled = _is_filled(w)
            filled += 1 if is_filled else 0
            flags = int(_res(w.get("/F", 0)) or 0)
            if flags & (_HIDDEN | _NOVIEW):
                continue                              # not shown to a person either
            app = _appearance(w)
            place = _placement(w, app) if app is not None else None
            if app is None or place is None:
                if is_filled:
                    raise FlattenError(
                        f"field '{field_name(w)}' holds a value but has no drawable "
                        f"appearance — flattening would lose it")
                continue                              # an empty field with nothing to draw
            counter += 1
            name = f"PPFF{counter}"
            ref = getattr(app, "indirect_reference", None)
            xobjects[name] = ref if ref is not None else _add(writer, app)
            sx, sy, tx, ty = place
            ops.append(f"q {sx:.6f} 0 0 {sy:.6f} {tx:.4f} {ty:.4f} cm /{name} Do Q")
            drawn += 1
            if is_filled and _inherited(w, "/FT") != "/Btn":
                pending.append((pno, _field_value(w)))

        # Remove the fields from this page (other annotations — links, notes —
        # are kept exactly as they were).
        annots = _res(page["/Annots"])
        keep = ArrayObject([r for r in annots
                            if not (isinstance(_res(r), DictionaryObject)
                                    and _res(r).get("/Subtype") == "/Widget")])
        if keep:
            page[NameObject("/Annots")] = keep
        else:
            del page["/Annots"]

        if not ops:
            continue

        # The page's own content is wrapped in q/Q so whatever graphics state it
        # leaves behind cannot displace the painted fields.
        raw = page.raw_get("/Contents") if "/Contents" in page else None
        existing = []
        if raw is not None:
            resolved = _res(raw)
            existing = list(resolved) if isinstance(resolved, ArrayObject) else [raw]
        page[NameObject("/Contents")] = ArrayObject(
            [_stream(writer, b"q\n")] + existing + [
                _stream(writer, b"Q\n"),
                _stream(writer, ("\n".join(ops) + "\n").encode("ascii")),
            ])

        res = DictionaryObject(_res(page["/Resources"])) if "/Resources" in page else DictionaryObject()
        xo = DictionaryObject(_res(res["/XObject"])) if "/XObject" in res else DictionaryObject()
        for name, ref in xobjects.items():
            xo[NameObject("/" + name)] = ref
        res[NameObject("/XObject")] = xo
        page[NameObject("/Resources")] = res

    root = writer._root_object
    if "/AcroForm" in root:
        del root["/AcroForm"]
    try:
        writer.compress_identical_objects(remove_identicals=False, remove_orphans=True)
    except Exception:                                  # noqa: BLE001
        pass                                           # size only — never a reason to fail

    part = dest.with_name(dest.name + ".part")
    try:
        with open(part, "wb") as fh:
            writer.write(fh)
        stats = _read_back(part, page_count, drawn, pending)
        os.replace(part, dest)
    except FlattenError:
        part.unlink(missing_ok=True)
        raise
    except Exception as exc:                           # noqa: BLE001
        part.unlink(missing_ok=True)
        raise FlattenError(f"the rewritten file could not be saved — {exc}")

    stats.update({"form_flattened": True, "form_fields": fields,
                  "form_filled": filled, "form_drawn": drawn})
    return stats


def _read_back(path: Path, page_count: int, drawn: int, pending) -> dict:
    """Open what was just written and confirm it is the same document.

    Hard failures are structural only: unreadable, different page count, or a
    field left behind. Whether each typed value can be found in the page text
    is REPORTED, not enforced — a combed or formatted field legitimately
    differs from what was typed, and a check that cries wolf on good files
    teaches people to ignore it.
    """
    check = PdfReader(str(path))
    if len(check.pages) != page_count:
        raise FlattenError(f"page count changed ({page_count} -> {len(check.pages)})")
    if any(_widgets(p) for p in check.pages):
        raise FlattenError("form fields were still present after flattening")
    by_page: dict[int, list[str]] = {}
    for pno, value in pending:
        if _norm(value):
            by_page.setdefault(pno, []).append(value)
    found = total = 0
    for pno, values in by_page.items():
        try:
            text = _norm(check.pages[pno].extract_text() or "")
        except Exception:                              # noqa: BLE001
            text = ""
        for v in values:
            total += 1
            found += 1 if _norm(v) in text else 0
    return {"form_text_found": found, "form_text_total": total}
