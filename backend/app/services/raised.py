"""What the adviser has already been asked or has already decided on a case, told to the
compliance review so that it does not ask again. It still tests the whole document."""
from __future__ import annotations

from app.services import answers_state, set_aside

_SAID = {"accepted": "accepted", "changed": "accepted in other words", "rejected": "rejected"}


def _one(text) -> str:
    return " ".join(str(text or "").replace("=====", "==").split())


def matters(review, drafts: list[dict], aside: list[dict], suggestions: dict, answers: list[dict]) -> list[dict]:
    """Each matter with its mark: {mark, title, lines, asks}."""
    out: list[dict] = []

    def add(kind, title, lines, asks=()):
        if _one(title):
            out.append({"mark": f"{kind}{len(out) + 1}", "title": _one(title), "lines": [x for x in lines if x],
                        "asks": [set_aside.key(q.get("ask")) for q in asks or []]})

    for coll in ("findings", "confirmations"):
        for i in (review or {}).get(coll, []) or []:
            title = i.get("title") or i.get("asked_as") or i.get("query")
            asked = i.get("asks") or ([{"ask": i.get("query") or i.get("asked_as")}])
            if answers_state.still_open(i):
                add("R", title, [f"asked and not yet answered: {_one(q['ask'])}"
                                 for q in answers_state.remaining(i)], asked)
            elif i.get("status") != "dismissed" and i.get("resolution") and not i.get("answered_with"):
                add("R", title, [f"answered by the adviser: {_one(i['resolution'])}"], asked)
    for d in drafts:
        for i in d.get("issues", []):
            if i.get("status", "open") == "open":
                add("D", i.get("title"), [f"asked and not yet answered: {_one(q['ask'])}"
                                          for q in answers_state.remaining(i)] or [_one(i.get("what"))], i.get("asks"))
            elif i.get("status") == "answered" and i.get("answer"):
                add("D", i.get("title"), [f"answered by the adviser: {_one(i['answer'])}"], i.get("asks"))
    for x in aside:
        add("A", x.get("title"), ["set aside by the adviser" + (f": {_one(x['reason'])}" if x.get("reason") else "")])
    for title, s in (suggestions or {}).items():
        add("S", title, [f"suggestion {_SAID.get(s.get('choice'), s.get('choice'))} by the adviser"
                         + (f": {_one(s.get('text'))}" if s.get("text") else "")])
    for a in answers:
        add("C", a.get("title"), [f"answered by the adviser: {_one(a.get('text'))}"], a.get("asks"))
    return out


def block(found: list[dict]) -> str:
    if not found:
        return ""
    body = "\n".join(f"[{m['mark']}] {m['title']}" + "".join(f"\n    {x}" for x in m["lines"]) for m in found)
    return ("===== MATTERS ALREADY PUT TO THE ADVISER =====\n"
            "Recorded by the app from earlier steps of this case. Assess every requirement as usual: this list never "
            "changes what is tested, a status or a severity. Where an entry, trace, cross-check or suggestion is the "
            "same matter as one listed, write it in full, set `already_raised` to that mark, and do not ask again for "
            "what is already asked, answered or decided there.\n"
            + body + "\n===== END MATTERS =====")


def mark(result: dict, found: list[dict]) -> None:
    """Turn each mark the review named into the words of the matter. One that names
    nothing is dropped, so nothing is shown as raised that was not.

    A row the review did not mark, whose every question is word for word one already
    put, is marked here. Only the question is held back; the row itself stays."""
    titles = {m["mark"]: m["title"] for m in found}
    put = {k: m["title"] for m in found for k in m.get("asks") or [] if k}
    number = {k: m["mark"] for m in found for k in m.get("asks") or [] if k and m["mark"].startswith("Q")}
    for k in ("ledger", "source_trace", "cross_checks", "good_to_have", "best_practice"):
        for row in result.get(k) or []:
            if isinstance(row, dict) and "already_raised" in row:
                named = str(row.pop("already_raised")).strip("[] ")
                title = titles.get(named)
                if title:
                    row["already_raised"] = title
                    if named.startswith("Q"):
                        row["same_as"] = named          # joins that matter on the list
            asked = [set_aside.key(q.get("ask")) for q in (row.get("asks") or [] if isinstance(row, dict) else [])]
            if asked and "already_raised" not in row and all(a in put for a in asked):
                row["already_raised"] = put[asked[0]]
                if asked[0] in number:
                    row["same_as"] = number[asked[0]]
