"""What the adviser has already been asked or has already decided on a case, told to the
compliance review so that it does not ask again. It still tests the whole document."""
from __future__ import annotations

from app.services import answers_state, set_aside

_SAID = {"accepted": "accepted", "changed": "accepted in other words", "rejected": "rejected"}


def _one(text) -> str:
    return " ".join(str(text or "").replace("=====", "==").split())


def matters(review, drafts: list[dict], aside: list[dict], suggestions: dict, answers: list[dict]) -> list[dict]:
    """Each matter with its mark: {mark, title, lines}."""
    out: list[dict] = []

    def add(kind, title, lines):
        if _one(title):
            out.append({"mark": f"{kind}{len(out) + 1}", "title": _one(title), "lines": [x for x in lines if x]})

    for coll in ("findings", "confirmations"):
        for i in (review or {}).get(coll, []) or []:
            if answers_state.still_open(i):
                add("R", i.get("title") or i.get("asked_as") or i.get("query"),
                    [f"asked and not yet answered: {_one(q['ask'])}" for q in answers_state.remaining(i)])
    for d in drafts:
        for i in d.get("issues", []):
            if i.get("status", "open") == "open":
                add("D", i.get("title"), [f"asked and not yet answered: {_one(q['ask'])}"
                                          for q in answers_state.remaining(i)] or [_one(i.get("what"))])
            elif i.get("status") == "answered" and i.get("answer"):
                add("D", i.get("title"), [f"answered by the adviser: {_one(i['answer'])}"])
    for x in aside:
        add("A", x.get("title"), ["set aside by the adviser" + (f": {_one(x['reason'])}" if x.get("reason") else "")])
    for title, s in (suggestions or {}).items():
        add("S", title, [f"suggestion {_SAID.get(s.get('choice'), s.get('choice'))} by the adviser"
                         + (f": {_one(s.get('text'))}" if s.get("text") else "")])
    for a in answers:
        add("C", a.get("title"), [f"answered by the adviser: {_one(a.get('text'))}"])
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
    nothing is dropped, so nothing is shown as raised that was not."""
    titles = {m["mark"]: m["title"] for m in found}
    for k in ("ledger", "source_trace", "cross_checks", "good_to_have", "best_practice"):
        for row in result.get(k) or []:
            if isinstance(row, dict) and "already_raised" in row:
                title = titles.get(str(row.pop("already_raised")).strip("[] "))
                if title:
                    row["already_raised"] = title
