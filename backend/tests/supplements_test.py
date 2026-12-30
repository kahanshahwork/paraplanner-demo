"""Supporting material: the app keeps the pages, saving, and what later stages get."""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _paths  # noqa: F401,E402

from app.services import ccm_tables, extension, supplements  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"  {detail}"))
    if not ok:
        FAILS.append(name)


def pdf(path: Path, pages: list[str]):
    """A minimal PDF with one line of text per page ('' for a page without text)."""
    n = len(pages)
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(n))}] /Count {n} >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, text in enumerate(pages):
        stream = f"BT /F1 10 Tf 40 700 Td ({text}) Tj ET" if text else ""
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {5 + 2 * i} 0 R >>")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    start = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
    path.write_bytes(out)


def rendered(folder, *docs):
    files, rows = [], []
    for sel, source, pages in docs:
        p = folder / f"{sel}.pdf"
        pdf(p, pages)
        files.append(SimpleNamespace(name=p.name, path=p, kind="pdf", sel_id=sel))
        rows.append({"id": sel, "rel_path": sel, "source": source, "src_hash": "h1", "ok": True})
    return SimpleNamespace(files=files, manifest=rows)


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    line = "01/02/2030 Entry of the listing amount 12.00 running 40.00"
    r = rendered(tmp, ("a", "Statement.pdf", ["Cover page of the statement with the summary", line, ""]))
    ccm = {"documents": [{"doc_id": "d1", "filename": "Statement.pdf"}], "areas": [],
           "supplementary": [
               {"doc_id": "d1", "first_page": 2, "last_page": 9, "title": "Listing", "shows": "Entries",
                "connection": "the balance", "notable": ["one reversal"]},
               {"doc_id": "d1", "first_page": 3, "title": "Chart", "shows": "A chart", "connection": "a goal",
                "printed": ["Total: 5"]},
               {"doc_id": "d1", "first_page": 1, "title": "Fee table", "left_out": "no connection"}]}
    out = supplements.attach(ccm, r)
    a, b, c = out["supplementary"]
    check("pages are clamped to the file", (a["first_page"], a["last_page"]) == (2, 9) and list(a["pages"]) == ["2", "3"], a)
    check("page text is kept", "Entry of the listing" in a["pages"]["2"], a["pages"])
    check("a page without text is marked", a["text_state"] == "partial" and b["text_state"] == "none")
    check("left out is not included", c["included"] is False and a["included"] is True)

    slim, block = ccm_tables.dump_with_tables(out, 1)
    check("later stages get the included items and page text once",
          "Entry of the listing" in block and block.count("Entry of the listing") == 1 and "Total: 5" in block, block)
    check("a left-out item is not sent", "Fee table" not in block and "Fee table" not in slim)
    check("the picture's JSON holds only an index", "Entry of the listing" not in slim and a["supp_id"] in slim)
    check("the extension input never carries it", "supplementary" not in extension.strip_internal(out))
    plain = {"documents": [], "areas": [], "supplementary": []}
    check("a case without any reads as before", ccm_tables.dump_with_tables(plain, 1)[1] == "")

    sent = json.loads(json.dumps(out))
    sent["supplementary"][0]["pages"] = {"2": "changed in the browser"}
    sent["supplementary"][2]["included"] = True
    del sent["supplementary"][1]
    sent["supplementary"].append({"supp_id": "s_made_up", "included": True})
    saved = supplements.canonical_on_save(sent, [out])["supplementary"]
    check("saving keeps the app's copy, the person's choices and nothing invented",
          [e["supp_id"] for e in saved] == [a["supp_id"], c["supp_id"]]
          and "Entry" in saved[0]["pages"]["2"] and saved[1]["included"] is True, saved)

    r2 = rendered(tmp, ("b", "Letter.pdf", ["A second document with its own schedule of amounts"]))
    more = supplements.attach({"documents": out["documents"] + [{"doc_id": "d2", "filename": "Letter.pdf"}],
                               "supplementary": [{"doc_id": "d2", "first_page": 1, "title": "Schedule",
                                                  "connection": "x"}]}, r2, out)
    check("adding a document keeps the earlier entries", [e["title"] for e in more["supplementary"]]
          == ["Listing", "Chart", "Fee table", "Schedule"])
    again = supplements.attach({"documents": out["documents"], "supplementary": [
        {"doc_id": "d1", "first_page": 2, "title": "Listing", "connection": "the balance"}]}, r, more)
    check("reading a document again replaces its entries",
          [e["title"] for e in again["supplementary"]] == ["Schedule", "Listing"])

    state = supplements.state_of(more, {"items": [{"id": "a", "ok": True, "src_hash": "h2"}]})
    check("updated and removed documents are shown",
          state[a["supp_id"]]["state"] == "updated" and state[more["supplementary"][3]["supp_id"]]["state"] == "removed")

print(f"\n{'all passed' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
