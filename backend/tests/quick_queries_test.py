"""Questions as they are read back: from a draft's notes, and from ticks in the Word file."""
import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import answers_import, asks, compliance   # noqa: E402

FAILED = []


def check(name, got, want):
    print(("  ok   " if got == want else "  FAIL ") + name)
    if got != want:
        FAILED.append(name)
        print("       got: ", got)


read = asks.from_lines("Ask: Which fund is it?\nAnswer: choose | Fund A | Fund B\nKnown: Both are named.\nAsk: Send the statement.\nAnswer: send")
check("each question keeps its kind, choices and what is held", read, [
    {"ask": "Which fund is it?", "answer": "choose", "options": ["Fund A", "Fund B"], "known": ["Both are named."]},
    {"ask": "Send the statement.", "answer": "send", "options": [], "known": []}])
check("an entry with no question is left out", asks.clean([{"ask": " "}, "x", None]), [])
check("an unknown kind with no choices is filled in", asks.clean([{"ask": "How much?", "answer": "?"}])[0]["answer"], "fill")

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def cell(text):
    runs = []
    for line in text.split("\n"):
        mark = {"☐": "2610", "☒": "2612"}.get(line[:1])
        head = f'<w:r><w:sym w:font="MS Gothic" w:char="{mark}"/></w:r>' if mark else ""
        runs.append(f"<w:p>{head}<w:r><w:t>{line[1:] if mark else line}</w:t></w:r></w:p>")
    return f"<w:tc>{''.join(runs)}</w:tc>"


def docx(*tables):
    body = "".join("<w:tbl>" + "".join("<w:tr>" + "".join(cell(c) for c in r) + "</w:tr>" for r in t) + "</w:tbl>" for t in tables)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
    return out.getvalue()


def answers(*tables):
    return [i["answer"] for i in answers_import.extract_answers(docx(*tables))["items"]]


one = [["Reference", "f1"], ["Question", "Which fund?"], ["Tick one", "☐ Fund A\n☒ Fund B"], ["Adviser's answer", ""]]
check("a ticked box is the answer", answers(one), ["Fund B"])
two = [["Reference", "f2"], ["Question 1", "Which fund?"], ["Tick one", "☒ Fund A\n☐ Fund B"],
       ["Question 2", "What balance?"], ["Adviser's answer", "Ten."]]
check("with several questions each tick names its own, and typed words follow", answers(two), ["Which fund? Fund A\nTen."])
table = [["Ref", "Question", "Why it matters", "Tick one", "Adviser's answer"], ["c1", "Is it so?", "", "☒ Yes\n☐ No", ""]]
check("a confirmation is answered by its tick", answers(table), ["Yes"])
check("nothing ticked and nothing typed is not an answer",
      answers([["Reference", "f3"], ["Tick one", "☐ Yes\n☐ No"], ["Adviser's answer", ""]]), [])

saved = {}
rec = {"state": "done", "result": {"good_to_have": [{"practice": "Add a table."}], "best_practice": []}}
compliance.disk.read_json = lambda *a, **k: rec
compliance._save = lambda r, team: saved.update(r)
compliance._file = lambda *a: None
held = compliance.suggestion("t", "c", "k", "r", "Add a table.", "changed", "A short one.", by_user="A")
check("a change is kept under the suggestion's words", (held["Add a table."]["choice"], saved["suggestions"]["Add a table."]["text"]), ("changed", "A short one."))
check("undo takes it back", compliance.suggestion("t", "c", "k", "r", "Add a table.", "", "", by_user="A"), {})
for bad in (("Not there.", "accepted", ""), ("Add a table.", "changed", " ")):
    try:
        compliance.suggestion("t", "c", "k", "r", *bad, by_user="A")
        check(f"refused: {bad[0]} {bad[1]}", "kept", "refused")
    except compliance.Refused:
        check(f"refused: {bad[0]} {bad[1]}", "refused", "refused")

sys.exit(1 if FAILED else 0)
