"""
Reading the adviser's answers back out of the Word file the queries were sent in.

THE ROUND TRIP. The Initial review's queries are exported as a Word document. The
adviser types an answer beside each one and returns the file. Until now those
answers were copied into the app by hand. This reads them straight out.

HOW A QUERY IS MATCHED TO ITS ANSWER. Not by position and not by wording — an
adviser may reorder, add a paragraph, or retype a question. Every query in the
exported file carries its own reference (`f3`, `c2`, `pp_1a2b3c4d`) in a row
labelled "Reference", and its answer sits in the row labelled "Adviser's answer".
The review itself carries a reference in the file's opening lines
("Review ref: rev_…") so a file made from an EARLIER review can be recognised
instead of having its answers attached to different queries that happen to share
a short id.

WHAT IS TAKEN, AND WHAT IS NOT. Only the answer cell's own text. Nothing the
adviser changed elsewhere in the file is read, and tracked deletions are ignored
(only text that is actually in the document counts). An empty answer is no
answer.

SAFETY. The file is untrusted input. It is size-limited, opened only as a zip,
and its XML is refused if it declares a doctype or an entity — which a genuine
Word file never does and an entity-expansion attack always must. Only the standard
library is used; nothing is executed or fetched.
"""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_BYTES = 8 * 1024 * 1024
MAX_XML = 40 * 1024 * 1024
_REVIEW_REF = re.compile(r"Review ref:\s*(rev_[A-Za-z0-9_\-]+)")


class AnswerFileError(ValueError):
    """The file cannot be read as a Word document. The message is shown to the
    person, so it says what to do."""


def _norm(s: str) -> str:
    s = (s or "").replace("’", "'").replace("‘", "'").strip().lower()
    return re.sub(r"[\s:]+$", "", s)


_BOXES = {"2610": "☐", "2612": "☒", "2611": "☒"}
_TICKED = ("☒", "☑")


def _picked(cell: str) -> list[str]:
    return [line.strip()[1:].strip() for line in cell.splitlines() if line.strip().startswith(_TICKED)]


def _ticks(rows) -> list[str]:
    """What was ticked in a per-query table, each with its question where there are several."""
    several = sum(1 for r in rows if r and re.fullmatch(r"question \d+", _norm(r[0]))) > 1
    question, out = "", []
    for r in rows:
        label = _norm(r[0]) if r else ""
        if label.startswith("question"):
            question = r[1].strip() if len(r) > 1 else ""
        elif label.startswith("tick") and len(r) > 1:
            picked = ", ".join(_picked(r[1]))
            if picked:
                out.append(f"{question} {picked}" if several else picked)
    return out


def _para_text(p) -> str:
    out = []
    for el in p.iter():
        tag = el.tag
        if tag == W + "t":
            out.append(el.text or "")
        elif tag == W + "tab":
            out.append(" ")
        elif tag == W + "br" or tag == W + "cr":
            out.append("\n")
        elif tag == W + "sym":                     # a tick box is drawn as a symbol
            out.append(_BOXES.get((el.get(W + "char") or "").upper(), ""))
    return "".join(out)


def _cell_text(tc) -> str:
    paras = [ _para_text(p) for p in tc.findall(W + "p") ]
    return "\n".join(x for x in paras).strip()


def body_of(data: bytes):
    """The body of a returned Word file, opened safely."""
    if not data or len(data) > MAX_BYTES:
        raise AnswerFileError("That file is empty or too large to be the returned query document.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise AnswerFileError("That is not a Word (.docx) file. Save the document as .docx and upload it again.")
    try:
        info = zf.getinfo("word/document.xml")
    except KeyError:
        raise AnswerFileError("That is not a Word (.docx) file. Save the document as .docx and upload it again.")
    if info.file_size > MAX_XML:
        raise AnswerFileError("That document is too large to read.")
    xml = zf.read("word/document.xml")
    head = xml[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in xml.lower()[:200000]:
        raise AnswerFileError("That file contains content that cannot be read safely.")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        raise AnswerFileError("That document could not be read. Re-save it from Word as .docx and try again.")
    body = root.find(W + "body")
    if body is None:
        raise AnswerFileError("That document has no content to read.")
    return body


def read_docx(data: bytes) -> tuple[str | None, list[list[list[str]]]]:
    """→ (review ref or None, tables) where each table is a list of rows and each
    row a list of cell texts."""
    body = body_of(data)

    review_ref = None
    tables: list[list[list[str]]] = []
    for child in body:
        if child.tag == W + "p":
            m = _REVIEW_REF.search(_para_text(child))
            if m and review_ref is None:
                review_ref = m.group(1)
        elif child.tag == W + "tbl":
            rows = []
            for tr in child.findall(W + "tr"):
                rows.append([_cell_text(tc) for tc in tr.findall(W + "tc")])
            tables.append(rows)
    return review_ref, tables


def extract_answers(data: bytes) -> dict:
    """→ {"review_id": str|None, "items": [{"ref", "kind", "answer"}], "blank": n}

    `kind` is "finding" for a per-query table, "confirmation" for a row of the
    confirmations table. `blank` counts queries found with no answer written."""
    review_id, tables = read_docx(data)
    items, blank = [], 0
    for rows in tables:
        if not rows:
            continue
        # a per-query table: two columns, label then content
        labels = {_norm(r[0]): (r[1] if len(r) > 1 else "") for r in rows if r}
        if "reference" in labels and any(k.startswith("adviser's answer") for k in labels):
            ref = labels["reference"].strip()
            typed = next(v for k, v in labels.items() if k.startswith("adviser's answer")).strip()
            ans = "\n".join([*_ticks(rows), typed] if typed else _ticks(rows))
            if ref:
                if ans:
                    items.append({"ref": ref, "kind": "finding", "answer": ans})
                else:
                    blank += 1
            continue
        # the confirmations table: a header row naming Ref and Adviser's answer
        header = [_norm(c) for c in rows[0]]
        if "ref" in header and any(h.startswith("adviser's answer") or h.startswith("answer") for h in header):
            ri = header.index("ref")
            ai = next(i for i, h in enumerate(header) if h.startswith("adviser's answer") or h.startswith("answer"))
            ti = next((i for i, h in enumerate(header) if h.startswith("tick")), None)
            for r in rows[1:]:
                if len(r) <= max(ri, ai):
                    continue
                ref, ans = r[ri].strip(), r[ai].strip()
                picked = _picked(r[ti]) if ti is not None and len(r) > ti else []
                ans = "\n".join([", ".join(picked), ans] if picked and ans else picked or [ans])
                if not ref:
                    continue
                if ans:
                    items.append({"ref": ref, "kind": "confirmation", "answer": ans})
                else:
                    blank += 1
    return {"review_id": review_id, "items": items, "blank": blank}
