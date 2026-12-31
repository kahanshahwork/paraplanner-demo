"""The approved CCM as a Word file an adviser can read.

Only the client picture itself: people, the recorded facts, and goals. Document references,
working notes, observations and attached tables stay in ParaIQ."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from app.services.question_file import _para, _run          # the same plain Word writing
_STATUS = {"established": "", "derived": " (worked out)", "not_disclosed": "Not disclosed",
           "not_held": "Not held", "conflicted": "Documents disagree, to be confirmed", "unknown": "Unknown"}
_KIND = {"goal": "Goal", "reason_for_advice": "Reason for advice", "scope_statement": "Scope"}


def _value(p: dict) -> str:
    v, unit, status = p.get("value"), p.get("unit"), p.get("status") or "unknown"
    said = _STATUS.get(status, "")
    if status not in ("established", "derived") or v is None or v == "":
        return said or "Not recorded"
    if unit == "AUD" and isinstance(v, (int, float)):
        v = f"${v:,.0f}" if float(v).is_integer() else f"${v:,.2f}"
    elif unit == "percent":
        v = f"{v}%"
    elif unit == "years":
        v = f"{v} years"
    return f"{v}{said}"


_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/'
          'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
          'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/'
          'document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '</Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/'
         'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
         '2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')


def write(path: Path, ccm: dict, *, client: str, case: str, version: int) -> None:
    body = [_para(_run(f"Client information: {client}", size=32, bold=True), after=40),
            _para(_run(f"{case} · approved CCM version {version}", color="6B6B70"), after=120)]

    def heading(text):
        body.append(_para(_run(str(text), size=26, bold=True, color="1F4FBF"), before=200, after=80, keep=True))

    people = ccm.get("subjects") or []
    if people:
        heading("People")
        for s in people:
            born = f", born {s['date_of_birth']}" if s.get("date_of_birth") else ""
            body.append(_para(_run(f"{s.get('display_name') or s.get('name') or ''} ({s.get('role') or 'subject'}){born}")))
    for area in ccm.get("areas") or []:
        rows = area.get("parameters") or []
        if not rows:
            continue
        heading(area.get("label") or area.get("area_id") or "")
        for p in rows:
            body.append(_para(_run(f"{p.get('label') or ''}: ", bold=True) + _run(_value(p))))
    # Goals and scope are the client's; adviser instructions and notes are working material.
    said = [n for n in ccm.get("narratives") or [] if (n.get("kind") or n.get("type")) in _KIND]
    if said:
        heading("Goals and reasons")
        for n in said:
            kind = _KIND[n.get("kind") or n.get("type")]
            body.append(_para(_run(f"{kind}: {n.get('statement') or n.get('verbatim') or n.get('text') or ''}")))
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.'
                f'openxmlformats.org/wordprocessingml/2006/main"><w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="11906" '
                'w:h="16838"/></w:sectPr></w:body></w:document>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/document.xml", document)
    Path(path).write_bytes(out.getvalue())
