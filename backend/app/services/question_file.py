"""The adviser's Word file: every open question of a case in one place, and reading it back.

Initial review, draft and compliance questions go out together. Each is short, is
answered by ticking a box or typing in a marked space, and the detail behind all of them
sits at the end. What was asked is kept beside the case under the file's own mark, so an
answer is matched to its question and never by guessing from the wording.
"""
from __future__ import annotations

import io
import re
import uuid
import zipfile
from datetime import datetime, timezone
from typing import Optional
from xml.sax.saxutils import escape

from app.core.config import DEFAULT_FIRM
from app.services import answers_import, compliance, drafting, practice, question_list, readiness, rounds, run_history
from app.storage import disk, paths
from app.storage.repositories import CaseRepo, ClientRepo

PLACE = "type here"
_REF = re.compile(r"\b(qf_[0-9a-f]{10})\b")
_NUMBER = re.compile(r"^\s*(S?\d+[a-z]?)\.\s+\S")
_TICKED = ("☒", "☑", "[x]", "[X]")
_BOXES = ("☐", *_TICKED, "[ ]")
DETAIL = "Full detail"
GROUPS = (("needed", "Needed before we can send it"), ("quick", "Quick checks"), ("suggestion", "Suggestions"))


def _dir(team: str, client_id: str, case_id: str):
    return paths.case_dir(DEFAULT_FIRM, team, client_id, case_id) / "question_files"


# --------------------------------------------------------------- what is open ---
def _lines(ask: dict) -> list[dict]:
    """The answer lines of one question: a box to tick, a space to type, or both."""
    kind, options = ask.get("answer"), ask.get("options") or []
    if kind == "choose" and options:
        return ([{"box": o, "value": o} for o in options]
                + [{"box": "Something else:", "value": "", "type": True}])
    if kind == "confirm":
        return [{"box": "Yes", "value": "Yes"}, {"box": "No, it is:", "value": "No", "type": True}]
    if kind == "send":
        return [{"box": "Attached to my reply", "value": "Sent"},
                {"box": "Not available:", "value": "Not available", "type": True}]
    return [{"text": "", "type": True}]


def _question(group: str, target: dict, ask: dict, title: str, detail) -> dict:
    return {"group": group, "target": target, "ask": ask["ask"], "kind": ask.get("answer") or "fill",
            "known": ask.get("known") or [], "lines": _lines(ask), "title": title,
            "detail": [(k, " ".join(str(v).split())) for k, v in detail if str(v or "").strip()]}


def _latest_compliance(team: str, client_id: str, case_id: str) -> Optional[dict]:
    for row in compliance.list_for_case(team, client_id, case_id):
        if row["state"] != "done":
            continue
        rec = compliance.get(team, client_id, case_id, row["review_id"])
        if rec and not rec["earlier_round"]:
            return rec
    return None


def _screen(team: str, client_id: str, case_id: str, only: str) -> tuple[str, str]:
    """(stage, run) of the screen asked about: "review", "draft:<id>", "compliance:<id>" or
    "" for everything open on the case."""
    stage, _, run = only.partition(":")
    if stage == "review" and not run:
        review = readiness.get_review(client_id, case_id, team=team)
        run = run_history.run_id_of(review, "review") if review else "none"
    return stage, run


def _suggestions(rec: Optional[dict]) -> list[dict]:
    out = []
    if not rec or not rec.get("result"):
        return out
    rid, chosen = rec["review_id"], rec.get("suggestions") or {}
    for kind in ("good_to_have", "best_practice"):
        for n, p in enumerate(rec["result"].get(kind) or []):
            title = p.get("practice")
            if not title or title in chosen or p.get("already_raised"):
                continue
            prefix = "good" if kind == "good_to_have" else "best"
            out.append({"group": "suggestion", "title": title, "ask": title, "kind": "suggestion",
                        "known": [p.get("what_it_would_add") or ""], "detail": [],
                        "target": {"store": "suggestion", "review": rid, "id": f"{prefix}-{n}", "title": title,
                                   "draft": rec.get("draft_id") or ""},
                        "lines": [{"box": "Accept", "value": "accepted"}, {"box": "Reject", "value": "rejected"},
                                  {"box": "Change to:", "value": "changed", "type": True}]})
    return out


def collect(team: str, client_id: str, case_id: str, *, only: str = "") -> list[dict]:
    """Every open question of one screen, or of the case, from the case's one list and
    under its numbers."""
    stage, run = _screen(team, client_id, case_id, only)
    found = []
    for m in question_list.open_matters(team, client_id, case_id, stage=stage, run=run):
        for a in m["left"]:
            q = _question(m["group"], {"store": "list", "matter": m["number"], "key": a["key"]}, a,
                          m["title"], [*m["detail"], *([("Note", "Raised by a check of an earlier text of the draft.")]
                                                        if m["earlier_text"] else [])])
            q["number"] = question_list.letters(m, a)
            found.append(q)
    order = [g for g, _ in GROUPS]
    found.sort(key=lambda q: (order.index(q["group"]), q["target"]["matter"], q["number"]))
    rec = None
    if stage == "compliance":
        rec = compliance.get(team, client_id, case_id, run)
    elif not stage:
        rec = _latest_compliance(team, client_id, case_id)
    for n, q in enumerate(_suggestions(rec), 1):
        q["number"] = f"S{n}"
        found.append(q)
    return found


# ------------------------------------------------------------- the Word file ---
_BAD = re.compile("[^\t\n -\ud7ff\ue000-�\U00010000-\U0010ffff]")


def _run(text: str, *, size=21, bold=False, color="1F1F23", fill="") -> str:
    props = (f'<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>{"<w:b/>" if bold else ""}'
             f'<w:color w:val="{color}"/><w:sz w:val="{size}"/>'
             + (f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ""))
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{escape(_BAD.sub("", text))}</w:t></w:r>'


def _para(content: str, *, before=0, after=60, indent=0, keep=False) -> str:
    return (f'<w:p><w:pPr>{"<w:keepNext/>" if keep else ""}<w:spacing w:before="{before}" w:after="{after}"/>'
            f'<w:ind w:left="{indent}"/></w:pPr>{content}</w:p>')


_BOX = ('<w:sdt><w:sdtPr><w14:checkbox><w14:checked w14:val="0"/>'
        '<w14:checkedState w14:val="2612" w14:font="MS Gothic"/><w14:uncheckedState w14:val="2610" w14:font="MS Gothic"/>'
        '</w14:checkbox></w:sdtPr><w:sdtContent><w:r><w:rPr><w:rFonts w:ascii="MS Gothic" w:eastAsia="MS Gothic" '
        'w:hAnsi="MS Gothic"/><w:sz w:val="22"/></w:rPr><w:t>☐</w:t></w:r></w:sdtContent></w:sdt>')


def _space() -> str:
    return ('<w:sdt><w:sdtPr><w:showingPlcHdr/><w:text w:multiLine="1"/></w:sdtPr><w:sdtContent>'
            + _run(f" {PLACE} ", color="7F7F7F", fill="FFF2CC") + "</w:sdtContent></w:sdt>")


def _answer_line(line: dict) -> str:
    if "box" not in line:
        return _para(_space(), indent=360)
    words = _BOX + _run("  " + line["box"])
    return _para(words + (_run("  ") + _space() if line.get("type") else ""), indent=360, after=40)


def build(questions: list[dict], *, heading: str, ref: str) -> bytes:
    body = [_para(_run("Questions for you", size=36, bold=True), after=40), _para(_run(heading), after=40)]
    count = {g: sum(1 for q in questions if q["group"] == g) for g, _ in GROUPS}
    s = lambda n: "" if n == 1 else "s"                                     # noqa: E731
    asked = [q for q in questions if q["group"] != "suggestion"]
    matters = len({q["target"].get("matter", q["number"]) for q in asked})
    bits = [asked and f"{matters} matter{s(matters)}, {len(asked)} question{s(len(asked))}.",
            count["suggestion"] and f"{count['suggestion']} suggestion{s(count['suggestion'])}."]
    body.append(_para(_run(" ".join(b for b in bits if b)), after=40))
    body.append(_para(_run("Tick a box or type in the yellow space, then send this file back. Full detail for each "
                           f"question is at the end. Ref: {ref}", color="6B6B70"), after=120))
    for group, label in GROUPS:
        rows = [q for q in questions if q["group"] == group]
        if rows:
            body.append(_para(_run(label, size=26, bold=True, color="1F4FBF"), before=200, after=100, keep=True))
        for q in rows:
            body.append(_para(_run(f"{q['number']}.  {q['ask']}", size=23, bold=True), before=160, after=40, keep=True))
            body += [_para(_run(k, size=17, color="6B6B70"), after=20, keep=True) for k in q["known"] if k]
            body += [_answer_line(line) for line in q["lines"]]
    details = [q for q in questions if q["detail"]]
    if details:
        body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        body.append(_para(_run(DETAIL, size=26, bold=True), after=40))
        body.append(_para(_run("You don't need to read this to answer.", color="6B6B70")))
        for q in details:
            body.append(_para(_run(f"{q['number']}. {q['title']}", size=19, bold=True), before=120, after=30, keep=True))
            body += [_para(_run(f"{k}: {v}", size=18), after=20) for k, v in q["detail"]]
    ns = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
          'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
          'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="w14"')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {ns}><w:body>{"".join(body)}'
                '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1100" w:bottom="1100" w:left="1100" '
                'w:right="1100" w:header="500" w:footer="500" w:gutter="0"/></w:sectPr></w:body></w:document>')
    types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/'
             'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
             'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/'
             'document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
             '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/'
            'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
    return out.getvalue()


def create(team: str, client_id: str, case_id: str, *, only: str = "") -> Optional[bytes]:
    """The file for what is open now on that screen, or None where nothing is."""
    questions = collect(team, client_id, case_id, only=only)
    if not questions:
        return None
    ref = f"qf_{uuid.uuid4().hex[:10]}"
    client = ClientRepo(team).get(client_id)
    case = CaseRepo(team).get(client_id, case_id)
    disk.write_json(_dir(team, client_id, case_id) / f"{ref}.json",
                    {"ref": ref, "at": datetime.now(timezone.utc).isoformat(),
                     "round": rounds.since(team, client_id, case_id), "questions": questions})
    heading = " · ".join(x for x in (getattr(client, "display_name", ""), getattr(case, "name", "")) if x)
    return build(questions, heading=heading, ref=ref)


# ---------------------------------------------------------------- reading back ---
def paragraphs(data: bytes) -> list[str]:
    """Every paragraph of the returned file, in order. Raises AnswerFileError."""
    root = answers_import.body_of(data)
    return [answers_import._para_text(p).replace("\xa0", " ") for p in root.iter(answers_import.W + "p")]


def ref_of(lines: list[str]) -> str:
    for line in lines:
        m = _REF.search(line)
        if m:
            return m.group(1)
    return ""


def _flat(s: str) -> str:
    return " ".join(str(s).replace("’", "'").split()).casefold()


def _without_place(s: str) -> str:
    return re.sub(rf"\s*{PLACE}\s*", " ", s, flags=re.I).strip(" :.\t\n")


def answer_of(q: dict, block: list[str]) -> tuple[str, str]:
    """What the lines under one question say: (answer, problem). Nothing is chosen for
    the adviser: two boxes where one is wanted is reported, not settled."""
    ticked, typed = [], []
    own = {_flat(k) for k in q["known"] if k}
    labels = sorted((ln for ln in q["lines"] if "box" in ln), key=lambda ln: -len(ln["box"]))
    for raw in block:
        line = " ".join(raw.split())
        if not line or _flat(line) in own:
            continue
        mark = next((b for b in _BOXES if line.startswith(b)), "")
        rest = line[len(mark):].strip()
        option = next((ln for ln in labels if _flat(rest).startswith(_flat(ln["box"].rstrip(":")))), None) if mark else None
        if option is None:
            said = _without_place(rest)
            if said:
                typed.append(said)
            if mark in _TICKED and not said:
                return "", "a ticked line could not be read"
            continue
        said = _without_place(rest[len(option["box"].rstrip(":")):])
        if mark in _TICKED:
            ticked.append(option)
        if said:
            typed.append(said)
            if mark not in _TICKED and option.get("type"):
                ticked.append(option)                  # typed beside it without ticking it
    ticked = list({id(o): o for o in ticked}.values())
    words = ". ".join(dict.fromkeys(typed))
    if len(ticked) > 1:
        return "", "more than one box is ticked: " + ", ".join(o["box"].rstrip(":") for o in ticked)
    if not ticked:
        return words, ""
    value, kind = ticked[0]["value"], q["kind"]
    if kind == "suggestion":
        if value == "changed":
            return (f"changed: {words}", "") if words else ("", "“Change to” is ticked with no words")
        return value, f"“{words}” was also typed" if words else ""
    if kind == "confirm" and value == "No":
        return (f"No: {words}" if words else "No"), ""
    if not value:                                       # "Something else"
        return (words, "") if words else ("", "“Something else” is ticked with nothing typed")
    return (f"{value}. {words}" if words else value), ""


_NOT_HERE = ("This file was not made from this case, or its record is no longer here. Download a new one.")


def _held(team: str, client_id: str, case_id: str, ref: str) -> dict:
    held = disk.read_json(_dir(team, client_id, case_id) / f"{ref}.json", default=None) if ref else None
    if not held:
        raise answers_import.AnswerFileError(_NOT_HERE)
    if held.get("round") != rounds.since(team, client_id, case_id):
        raise answers_import.AnswerFileError(
            "This file was made before the latest fresh reading, or by an earlier version of the app, so its "
            "answers are not recorded. Download a new one.")
    return held


def read(team: str, client_id: str, case_id: str, data: bytes) -> dict:
    """The answers in a returned file, each beside what it would answer. Nothing is written."""
    lines = paragraphs(data)
    ref = ref_of(lines)
    questions = _held(team, client_id, case_id, ref)["questions"]
    blocks: dict[str, list[str]] = {}
    order = [q["number"] for q in questions]
    headings = {q["number"]: _flat(f"{q['number']}. {q['ask']}")[:24] for q in questions}
    at = None
    for line in lines:
        if _flat(line) == _flat(DETAIL):
            break
        m = _NUMBER.match(line)
        if m and m.group(1) in order and m.group(1) not in blocks and _flat(line).startswith(headings[m.group(1)]):
            at = m.group(1)
            blocks[at] = []
            continue
        if any(_flat(line) == _flat(label) for _, label in GROUPS):
            at = None
            continue
        if at:
            blocks[at].append(line)
    open_now = {_target_key(q) for q in collect(team, client_id, case_id)}
    matches, unmatched, blank = [], [], 0
    for q in questions:
        answer, problem = answer_of(q, blocks.get(q["number"], []))
        if not answer:
            if problem:
                unmatched.append({"ref": q["number"], "answer": f"{q['ask']} ({problem})"})
            else:
                blank += 1
            continue
        still = _target_key(q) in open_now
        matches.append({"id": q["number"], "kind": q["target"]["store"], "title": q["title"], "query": q["ask"],
                        "answer": answer, "existing_answer": "", "status": "open" if still else "closed",
                        "will_replace": not still, "note": problem})
    return {"file_review_id": ref, "current_review_id": ref, "same_review": True, "file_has_reference": True,
            "matches": matches, "unmatched": unmatched, "blank": blank}


def _target_key(q: dict) -> tuple:
    t = q["target"]
    return (t["store"], t.get("matter"), t.get("key"), t.get("id"))


def apply(team: str, client_id: str, case_id: str, ref: str, items: list[dict], *, by: str) -> int:
    """Record the answers the person confirmed, each against the question it was made for."""
    if not _REF.fullmatch(ref or ""):
        raise answers_import.AnswerFileError("That file has no reference.")
    by_number = {q["number"]: q for q in _held(team, client_id, case_id, ref)["questions"]}
    done = 0
    for it in items:
        q, answer = by_number.get(str(it.get("id"))), str(it.get("answer") or "").strip()
        if not q or not answer:
            continue
        t = q["target"]
        if t["store"] == "list":
            a = question_list.write_question(team, client_id, case_id, t["matter"], t["key"], answer, by=by)
            if a is None:
                continue
            practice.record(team, client_id, [a], {"0": answer}, by=by)
        else:
            try:
                choice, _, text = answer.partition(": ")
                compliance.suggestion(team, client_id, case_id, t["review"], t["title"], choice, text, by_user=by)
                if t.get("draft") and choice != "rejected":
                    drafting.set_issue(team, client_id, case_id, t["draft"],
                                       question_list.draft_key(t["review"], t["id"]),
                                       status=None, answer="Accepted" if choice == "accepted" else text)
            except (drafting.Refused, compliance.Refused):
                continue                                    # removed since the file was made
        done += 1
    return done
