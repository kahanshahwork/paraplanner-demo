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
from app.services import answers_import, answers_state, compliance, drafting, readiness, rounds, set_aside
from app.storage import disk, paths
from app.storage.repositories import CaseRepo, ClientRepo

PLACE = "type here"
_REF = re.compile(r"\b(qf_[0-9a-f]{10})\b")
_NUMBER = re.compile(r"^\s*(S?\d+)\.\s+\S")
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


def _question(group: str, target: dict, ask: dict, title: str, detail: list[tuple[str, str]]) -> dict:
    return {"group": group, "target": target, "ask": ask["ask"], "kind": ask.get("answer") or "fill",
            "known": ask.get("known") or [], "lines": _lines(ask), "title": title,
            "detail": [(k, " ".join(str(v).split())) for k, v in detail if str(v or "").strip()]}


def _of_matter(item: dict, asks: list[dict]) -> list[tuple[int, dict]]:
    """The questions of a matter still waiting, each with its place."""
    left = answers_state.remaining({**item, "asks": asks})
    return [(i, a) for i, a in enumerate(asks) if a in left]


def _from_review(review: Optional[dict]) -> list[dict]:
    out = []
    for f in (review or {}).get("findings", []) or []:
        if not answers_state.still_open(f):
            continue
        title = f.get("title") or f.get("query") or "Question"
        asks = f.get("asks") or ([] if f.get("asked_in") or not f.get("query")
                                 else [{"ask": f["query"], "answer": "fill"}])
        found = [*(f.get("holds") or []), *(f.get("missing_items") or []), f.get("detail") or ""]
        detail = [("Found", "; ".join(str(x).strip().rstrip(".;") for x in found if str(x).strip())),
                  ("Why it matters", f.get("why"))]
        for i, a in _of_matter(f, asks):
            group = "needed" if f.get("severity") == "blocking" else "quick"
            out.append(_question(group, {"store": "review", "id": f["finding_id"], "part": i}, a, title, detail))
    for c in (review or {}).get("confirmations", []) or []:
        if c.get("status") == "open" and c.get("asked_as") and not c.get("resolution") and not c.get("asked_in"):
            out.append(_question("quick", {"store": "review", "id": c["confirmation_id"], "part": 0},
                                 {"ask": c["asked_as"], "answer": "confirm"}, c["asked_as"],
                                 [("Why it matters", c.get("means"))]))
    return out


def _latest_drafts(team: str, client_id: str, case_id: str) -> list[dict]:
    got = [drafting.get(team, client_id, case_id, r["draft_id"])
           for r in drafting.list_drafts(team, client_id, case_id)]
    got = sorted((d for d in got if d and not rounds.is_earlier(team, client_id, case_id, d["created_at"])),
                 key=lambda d: d["created_at"])
    return list({d["kind"]: d for d in got}.values())       # the newest of each kind of advice


def _from_drafts(drafts: list[dict]) -> list[dict]:
    out = []
    for d in drafts:
        for i in d.get("issues", []):
            if i.get("status", "open") != "open" or i.get("kind") == "suggestion" or i.get("asked_in"):
                continue
            fix = (d.get("fixes") or {}).get(i["id"]) or {}
            if fix.get("state") in ("ready", "applied"):
                continue                                    # wording is ready: nothing to ask
            asks = fix.get("asks") or i.get("asks") or []
            if not asks:
                wanted = fix.get("question") or fix.get("what") or i.get("do") or i.get("title")
                asks = [{"ask": wanted, "answer": "fill"}]
            detail = [("Found", i.get("what")), ("Why it matters", i.get("why") or fix.get("why")),
                      ("In the document", i.get("quote"))]
            for n, a in _of_matter(i, asks):
                out.append(_question("needed" if i.get("level") == "must" else "quick",
                                     {"store": "draft", "draft": d["draft_id"], "id": i["id"], "part": n},
                                     a, i.get("title") or "", detail))
    return out


def _latest_compliance(team: str, client_id: str, case_id: str) -> Optional[dict]:
    for row in compliance.list_for_case(team, client_id, case_id):
        if row["state"] != "done":
            continue
        rec = compliance.get(team, client_id, case_id, row["review_id"])
        if rec and not rec["earlier_round"]:
            return rec
    return None


def draft_key(review_id: str, row_key: str) -> str:
    """The mark a draft keeps a compliance answer under (ReportOnDocument.keyOf)."""
    return f"c{review_id[-6:]}-{row_key}"[:40]


def _from_compliance(rec: Optional[dict], draft: Optional[dict]) -> list[dict]:
    if not rec or not rec.get("result"):
        return []
    result, rid, out = rec["result"], rec["review_id"], []
    acked = {a["entry_id"] for a in rec.get("acknowledgements") or [] if a["review_id"] == rid}
    rows = [(e["entry_id"], e, e.get("title"), e.get("finding")) for e in result.get("ledger") or []
            if e.get("applies") and e.get("status") not in compliance.MET and e["entry_id"] not in acked]
    rows += [(t["trace_id"], t, t.get("item"), t.get("source_needed")) for t in result.get("source_trace") or []
             if t.get("outcome") != "matched"]
    off = [x for x in result.get("cross_checks") or [] if x.get("agrees") is False]
    rows += [(f"sum-{n}", x, x.get("what"), x.get("working")) for n, x in enumerate(off)]
    for key, row, title, found in rows:
        if not row.get("asks") or row.get("already_raised") or row.get("asked_in"):
            continue
        if draft:
            held = {"parts": (draft.get("input_parts") or {}).get(draft_key(rid, key)),
                    "resolution": (draft.get("inputs") or {}).get(draft_key(rid, key))}
        else:
            got = (rec.get("answers") or {}).get(key) or {}
            held = {"parts": got.get("parts"), "resolution": got.get("text")}
        for i, a in _of_matter(held, row["asks"]):
            out.append(_question("needed", {"store": "compliance", "review": rid, "id": key, "part": i,
                                            "draft": draft["draft_id"] if draft else ""},
                                 a, title or "", [("Found", found)]))
    chosen = rec.get("suggestions") or {}
    for kind in ("good_to_have", "best_practice"):
        for n, p in enumerate(result.get(kind) or []):
            title = p.get("practice")
            if not title or title in chosen or p.get("already_raised"):
                continue
            prefix = "good" if kind == "good_to_have" else "best"
            out.append({"group": "suggestion", "title": title, "ask": title, "kind": "suggestion",
                        "known": [p.get("what_it_would_add") or ""], "detail": [],
                        "target": {"store": "suggestion", "review": rid, "id": f"{prefix}-{n}", "title": title,
                                   "draft": draft["draft_id"] if draft else ""},
                        "lines": [{"box": "Accept", "value": "accepted"}, {"box": "Reject", "value": "rejected"},
                                  {"box": "Change to:", "value": "changed", "type": True}]})
    return out


def collect(team: str, client_id: str, case_id: str, *, only: str = "") -> list[dict]:
    """Every open question of the case's current round, in the order it goes out.
    `only="review"` gives the initial review's questions alone."""
    review = readiness.get_review(client_id, case_id, team=team)
    drafts = [] if only == "review" else _latest_drafts(team, client_id, case_id)
    rec = None if only == "review" else _latest_compliance(team, client_id, case_id)
    draft = drafting.get(team, client_id, case_id, rec["draft_id"]) if rec and rec.get("draft_id") else None
    aside = {set_aside.key(x["title"]) for x in set_aside.read(team, client_id, case_id)}
    found, seen = [], set()
    for q in [*_from_review(review), *_from_drafts(drafts), *_from_compliance(rec, draft)]:
        words = set_aside.key(q["ask"])
        if set_aside.key(q["title"]) in aside or words in seen:      # the same question goes out once
            continue
        seen.add(words)
        found.append(q)
    order = [g for g, _ in GROUPS]
    found.sort(key=lambda q: order.index(q["group"]))
    n = s = 0
    for q in found:
        if q["group"] == "suggestion":
            s += 1
            q["number"] = f"S{s}"
        else:
            n += 1
            q["number"] = str(n)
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
    bits = [count["needed"] and f"{count['needed']} needed before we can send the advice.",
            count["quick"] and f"{count['quick']} quick check{s(count['quick'])}.",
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
    """The file for what is open now, or None where nothing is."""
    questions = collect(team, client_id, case_id, only=only)
    if not questions:
        return None
    ref = f"qf_{uuid.uuid4().hex[:10]}"
    client = ClientRepo(team).get(client_id)
    case = CaseRepo(team).get(client_id, case_id)
    disk.write_json(_dir(team, client_id, case_id) / f"{ref}.json",
                    {"ref": ref, "at": datetime.now(timezone.utc).isoformat(), "questions": questions})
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


_EARLIER = "asked before the latest fresh reading, so it is not recorded"


def _ended(team: str, client_id: str, case_id: str, made_at: str, q: dict) -> bool:
    """Whether a question of a returned file belongs to a round that has ended. A file
    made after the fresh reading can still hold one, so each is checked where it lives."""
    if not rounds.since(team, client_id, case_id):
        return False
    if rounds.is_earlier(team, client_id, case_id, made_at):
        return True
    t = q["target"]
    if t["store"] == "review":
        # A new review numbers its matters from the start again: the id alone is not enough.
        review = readiness.get_review(client_id, case_id, team=team) or {}
        item = next((i for part in ("findings", "confirmations") for i in review.get(part) or []
                     if (i.get("finding_id") or i.get("confirmation_id")) == t["id"]), None)
        return not item or q["title"] not in (item.get("title"), item.get("query"), item.get("asked_as"), "Question")
    made = []
    if t.get("draft"):
        made.append((drafting.get(team, client_id, case_id, t["draft"]) or {}).get("created_at"))
    if t.get("review"):
        made.append((compliance.get(team, client_id, case_id, t["review"]) or {}).get("created_at"))
    return any(at and rounds.is_earlier(team, client_id, case_id, at) for at in made)


def read(team: str, client_id: str, case_id: str, data: bytes) -> dict:
    """The answers in a returned file, each beside what it would answer. Nothing is written."""
    lines = paragraphs(data)
    ref = ref_of(lines)
    held = disk.read_json(_dir(team, client_id, case_id) / f"{ref}.json", default=None) if ref else None
    if not held:
        raise answers_import.AnswerFileError(
            "This file was not made from this case, or its record is no longer here. Download a new one.")
    questions = held["questions"]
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
        if _ended(team, client_id, case_id, held.get("at"), q):
            unmatched.append({"ref": q["number"], "answer": f"{q['ask']} ({_EARLIER})"})
            continue
        still = _target_key(q) in open_now
        matches.append({"id": q["number"], "kind": q["target"]["store"], "title": q["title"], "query": q["ask"],
                        "answer": answer, "existing_answer": "", "status": "open" if still else "closed",
                        "will_replace": not still, "note": problem})
    return {"file_review_id": ref, "current_review_id": ref, "same_review": True, "file_has_reference": True,
            "matches": matches, "unmatched": unmatched, "blank": blank}


def _target_key(q: dict) -> tuple:
    t = q["target"]
    return (t["store"], t.get("id"), t.get("part"), q["ask"])


def apply(team: str, client_id: str, case_id: str, ref: str, items: list[dict], *, by: str) -> int:
    """Record the answers the person confirmed, each where its question lives."""
    if not _REF.fullmatch(ref or ""):
        raise answers_import.AnswerFileError("That file has no reference.")
    held = disk.read_json(_dir(team, client_id, case_id) / f"{ref}.json", default=None) or {}
    by_number = {q["number"]: q for q in held.get("questions", [])}
    done = 0
    for it in items:
        q, answer = by_number.get(str(it.get("id"))), str(it.get("answer") or "").strip()
        if not q or not answer or _ended(team, client_id, case_id, held.get("at"), q):
            continue
        t = q["target"]
        parts = {str(t.get("part", 0)): answer}
        try:
            if t["store"] == "review":
                got = readiness.patch_finding(client_id, case_id, t["id"],
                                              {"parts": parts, "answer_source": "word", "by": by}, team=team)
                if got is None:
                    continue
            elif t["store"] == "draft":
                _to_draft_issue(team, client_id, case_id, t, parts, answer, by)
            elif t["store"] == "compliance":
                if t.get("draft"):
                    _to_draft_input(team, client_id, case_id, t, parts, by)
                else:
                    compliance.answer(team, client_id, case_id, t["review"], t["id"], parts, by_user=by)
            else:
                choice, _, text = answer.partition(": ")
                compliance.suggestion(team, client_id, case_id, t["review"], t["title"], choice, text, by_user=by)
                if t.get("draft") and choice != "rejected":
                    drafting.set_issue(team, client_id, case_id, t["draft"], draft_key(t["review"], t["id"]),
                                       status=None, answer="Accepted" if choice == "accepted" else text)
        except (drafting.Refused, compliance.Refused):
            continue                                    # removed since the file was made
        done += 1
    return done


def _to_draft_issue(team, client_id, case_id, t, parts, answer, by):
    rec = drafting.get(team, client_id, case_id, t["draft"]) or {}
    item = next((i for i in rec.get("issues", []) if i["id"] == t["id"]), None)
    if item is None:
        raise drafting.Refused("That matter is not on this draft.")
    fix = (rec.get("fixes") or {}).get(t["id"]) or {}
    if fix.get("asks") or item.get("asks"):
        drafting.set_issue(team, client_id, case_id, t["draft"], t["id"], status=None, answer=None, parts=parts, by=by)
    else:
        drafting.set_issue(team, client_id, case_id, t["draft"], t["id"], status=None, answer=answer)


def _to_draft_input(team, client_id, case_id, t, parts, by):
    rec = compliance.get(team, client_id, case_id, t["review"]) or {}
    row = compliance.asked_of(rec.get("result") or {}, t["id"])
    draft = drafting.get(team, client_id, case_id, t["draft"]) or {}
    if not row or not draft:
        raise drafting.Refused("That question is no longer there.")
    key = draft_key(t["review"], t["id"])
    held = {"asks": row["asks"], "parts": (draft.get("input_parts") or {}).get(key)}
    words, _ = answers_state.set_parts(held, parts)
    drafting.set_issue(team, client_id, case_id, t["draft"], key, status=None, answer=words, parts=held["parts"])
    from app.services import practice
    practice.record(team, client_id, row["asks"], held["parts"], by=by)
