#!/usr/bin/env python3
"""Spreadsheets kept whole beside the picture — and what the later models get.

    python tests/ccm_tables_test.py

A stand-in model replaces the provider (no key, no network). Real: the upload,
the prepare, the spreadsheet reader, the extraction stream, the save route, and
the text the readiness review and the SoA chat would be sent.

THE DESIGN BEING PINNED. The extraction model still reads a workbook and chooses
the parameters, exactly as before. The app ALSO attaches the whole workbook to
the picture (a `tables` section it owns). A cashflow keeps "inflation" and
"return" as parameters, and the review and the chat get the year-by-year table
too, with a line saying which parameters came from it.

WHAT THIS PINS.
  ATTACH      the run that read a workbook attaches it: the Markdown the model
              read, the structured grid a person sees, the document id the model
              gave it. The model never sees or writes the section.
  LINKS       the parameters taken from a workbook are found from the provenance
              they already carry — so an edited, added or deleted parameter never
              leaves a stale link.
  ADDING      a later run keeps the tables of workbooks it did not read and adds
              the new one; the picture sent to the model for an addition carries
              no tables.
  REVISED     a workbook revised after it was read shows "updated" until it is
              read again; reading it replaces ITS table in place (the other is
              untouched); a differently named file is a second table; one no
              longer in the case shows "removed".
  SAVING      what the browser sends back cannot alter a table (the stored one
              is kept by id), an id the app never stored is dropped, and removing
              one is honoured.
  FOR MODELS  no tables -> the CCM text is byte-for-byte what it always was;
              with tables -> a slim index in the JSON, the full Markdown after
              END CCM with the parameter list; over the budget a table is left
              out WHOLE and named, never cut in half.

MUTATION CHECK: drop `ccm_tables.attach` from the stream -> the attach checks fail;
make `canonical_on_save` return its input -> the tamper checks fail; make
`for_prompt` ignore the budget -> the budget checks fail; stop `strip_internal`
removing "tables" -> the "no tables sent to the model" check fails.
"""
import io
import json
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="pptables-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ.setdefault("PP_DEFAULT_EXTRACTION_MODEL", "openrouter:test/default-model")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                       # noqa: E402
import test_activation_support                           # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL",
              "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient                # noqa: E402
from openpyxl import Workbook                            # noqa: E402
from app.main import app                                  # noqa: E402
from app.services import (ccm_tables, extension, model_router,  # noqa: E402
                          extraction as xs, soa, readiness)

PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}" + (f"\n         {note}" if note else ""))


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def cashflow(rate=0.07, years=5):
    wb = Workbook()
    ws = wb.active
    ws.title = "Projection"
    ws["A1"], ws["B1"] = "Return", rate
    ws["B1"].number_format = "0.0%"
    ws["A2"], ws["B2"] = "Inflation", 0.025
    ws["B2"].number_format = "0.0%"
    ws["A4"], ws["B4"], ws["C4"] = "Year", "Balance", "Net cashflow"
    for i in range(years):
        ws.cell(row=5 + i, column=1, value=2026 + i)
        ws.cell(row=5 + i, column=2, value=1234.5 + i * 1000).number_format = "#,##0"
        ws.cell(row=5 + i, column=3, value=-500.25 * (i + 1)).number_format = "#,##0.00"
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def sheet(text):
    wb = Workbook()
    wb.active["A1"] = text
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def P(pid, label, value, doc="d1", owner="s1", **kw):
    return {"param_id": pid, "owner": owner, "label": label, "value": value, "unit": "percent",
            "status": "established", "authored_by": "model",
            "provenance": [{"doc_id": doc, "page": None, "excerpt": f"{label} {value}"}], **kw}


FIRST = {
    "subjects": [{"subject_id": "s1", "display_name": "Alex"}],
    "documents": [{"doc_id": "d1", "filename": "Cashflow.md"}],
    "areas": [{"area_id": "a1", "label": "Projection assumptions", "parameters": [
        P("p1", "Return", 7), P("p2", "Inflation", 2.5)]}],
    "narratives": [], "observations": [],
}
sent = []
reply = {"ccm": FIRST}


def fake_stream(**kw):
    sent.append(kw["messages"])
    text = json.dumps(reply["ccm"])
    yield {"type": "delta", "text": text}
    yield {"type": "done", "text": text, "tokens_in": 10, "tokens_out": 5}


xs.comprehension_system_prompt = lambda: "test system prompt"
model_router.router.stream = fake_stream


def flat(content):
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))


def run(c, base, qs=""):
    r = c.get(f"{base}/extract-stream{qs}")
    ev = [json.loads(f[5:]) for f in r.text.split("\n\n") if f.startswith("data:")]
    return r, ev


with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1",
                                     "display_name": "Owner", "firm_name": "Tables Firm"})
    adv = c.post("/api/advisors", json={"name": "Ann"}).json()["advisor_id"]
    cid = c.post("/api/clients", json={"display_name": "Alex", "advisor_id": adv}).json()["client_id"]
    case = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2026", "name": "FY"}).json()["case_id"]
    base = f"/api/clients/{cid}/cases/{case}"

    def upload(name, data):
        return c.post(f"{base}/upload", files={"files": (name, data, XLSX)})

    def select(*ids):
        r_ = c.put(f"{base}/selection", json={"selected": list(ids)})
        assert r_.status_code == 200, r_.text

    def draft():
        return c.get(f"{base}/extraction").json()["draft_ccm"]

    print("\n-- the run that reads a workbook attaches it -----------------")
    upload("Cashflow.xlsx", cashflow())
    c.post(f"{base}/prepare")
    select("Cashflow.xlsx")
    r, ev = run(c, base)
    if not any(e.get("type") == "complete" for e in ev):
        print("   (no complete event)", r.status_code, r.text[:800])
    done = [e for e in ev if e.get("type") == "complete"][0]
    d = draft()
    ts = d.get("tables") or []
    check("the stored draft carries one table", len(ts), 1)
    t = ts[0] if ts else {}
    check("it names the workbook", (t.get("name"), t.get("rendered")), ("Cashflow.xlsx", "Cashflow.md"))
    check("it holds the Markdown the model read, whole",
          "Net cashflow" in t.get("md", "") and "| 2030 |" in t.get("md", ""), True)
    check("…and that is the very text that went to the model",
          t.get("md", "") in flat(sent[-1][1]["content"]), True)
    check("it holds the structured grid a person sees",
          [s["name"] for s in (t.get("grid") or {}).get("sheets", [])], ["Projection"])
    check("the grid's cells are the formatted text (1,235 not 1,234 — Excel's rounding)",
          any("1,235" in cell for s in t["grid"]["sheets"] for r_ in s["rows"] for cell in r_["cells"]), True)
    check("it is linked to the document the model named", t.get("doc_id"), "d1")
    check("it is the app's, not the model's", t.get("authored_by"), "app")
    check("the picture sent to the browser on the wire does not carry the tables",
          "tables" not in done["ccm"], True)
    check("the run reports what it attached", done.get("tables_report", {}).get("added"), ["Cashflow.xlsx"])
    check("the model was NOT given a tables section in its input",
          '"tables"' not in flat(sent[-1][1]["content"]), True)

    print("\n-- the parameters that came from it are found, not stored ----")
    links = ccm_tables.linked_params(d, t)
    check("both parameters are found through their provenance",
          sorted(p["param_id"] for p in links), ["p1", "p2"])
    d2 = json.loads(json.dumps(d))
    d2["areas"][0]["parameters"].append(P("p9", "Fee", 1.1, doc="d1"))
    d2["areas"][0]["parameters"] = [p for p in d2["areas"][0]["parameters"] if p["param_id"] != "p1"]
    check("an added parameter appears, a deleted one is gone — no stale link",
          sorted(p["param_id"] for p in ccm_tables.linked_params(d2, d2["tables"][0])), ["p2", "p9"])
    d3 = json.loads(json.dumps(d))
    d3["areas"][0]["parameters"].append(P("p10", "Other", 3, doc="d7"))
    check("a parameter from another document is not linked",
          "p10" in [p["param_id"] for p in ccm_tables.linked_params(d3, d3["tables"][0])], False)
    for fname in ("Cashflow.xlsx", "cashflow.MD", "Cashflow"):
        dd = {"documents": [{"doc_id": "dx", "filename": fname}], "tables": [dict(t, doc_id=None)]}
        ccm_tables.link_documents(dd)
        check(f"the model naming the file {fname!r} still finds it", dd["tables"][0]["doc_id"], "dx")
    dn = {"documents": [{"doc_id": "dx", "filename": "something else.pdf"}], "tables": [dict(t, doc_id="old")]}
    ccm_tables.link_documents(dn)
    check("no matching document: attached all the same, linked to nothing", dn["tables"][0]["doc_id"], None)

    print("\n-- approving: the saved picture keeps them -------------------")
    r = c.put(f"{base}/ccm", json={"ccm": d})
    saved = c.get(f"{base}/ccm").json()
    check("the saved CCM carries the table", len(saved["ccm"].get("tables") or []), 1)
    check("the screen is told its state and budget",
          (saved["tables_meta"]["state"].get(t["table_id"], {}).get("state"),
           saved["tables_meta"]["budget"]["omitted"]), ("current", []))
    check("and which parameters it came from",
          sorted(p["param_id"] for p in saved["tables_meta"]["links"][t["table_id"]]), ["p1", "p2"])

    print("\n-- what the browser sends back cannot alter a table ----------")
    tampered = json.loads(json.dumps(saved["ccm"]))
    tampered["tables"][0]["md"] = "| forged |"
    tampered["tables"][0]["grid"] = {"sheets": []}
    tampered["tables"].append({"table_id": "t_invented", "name": "x.xlsx", "md": "| x |"})
    c.put(f"{base}/ccm", json={"ccm": tampered})
    after = c.get(f"{base}/ccm").json()["ccm"]["tables"]
    check("the stored table is kept, the forgery is not", after[0]["md"] == t["md"], True)
    check("a table the app never stored is dropped", [x["table_id"] for x in after], [t["table_id"]])
    removed = json.loads(json.dumps(saved["ccm"]))
    removed["tables"] = []
    c.put(f"{base}/ccm", json={"ccm": removed})
    check("removing a table is honoured", c.get(f"{base}/ccm").json()["ccm"].get("tables"), [])
    c.put(f"{base}/ccm", json={"ccm": d})                                     # put it back for what follows

    print("\n-- the later models get the picture AND the table ------------")
    ccm_now = c.get(f"{base}/ccm").json()["ccm"]
    soa_text = soa.render_ccm_for_prompt(ccm_now)
    rev_text = readiness._render_ccm(ccm_now)
    for who, text in (("the SoA chat", soa_text), ("the readiness review", rev_text)):
        check(f"{who}: the full table is after END CCM", text.index("===== END CCM =====") < text.index("| 2030 |"), True)
        check(f"{who}: it says which parameters came from the workbook",
              "Return [Alex] (p1)" in text and "Inflation [Alex] (p2)" in text, True)
        check(f"{who}: the CCM JSON holds only a slim index, not the table",
              text[: text.index("===== END CCM =====")].count("| 2030 |"), 0)
        check(f"{who}: the index points at the table",
              '"full_table": "attached after the CCM"' in text, True)
    bare = {k: v for k, v in ccm_now.items() if k != "tables"}
    check("a CCM with no tables is sent EXACTLY as it always was (cache-safe)",
          soa.render_ccm_for_prompt(bare).split("===== END CCM =====")[0].split("\n\n", 1)[1].strip()
          == json.dumps(bare, ensure_ascii=False, indent=2), True)
    check("…and has no tables block", "ATTACHED TABLES" in soa.render_ccm_for_prompt(bare), False)

    print("\n-- a revised workbook ----------------------------------------")
    upload("Cashflow.xlsx", cashflow(rate=0.05))
    c.post(f"{base}/prepare")
    meta = c.get(f"{base}/ccm").json()["tables_meta"]
    check("until it is read again the table says UPDATED",
          meta["state"][t["table_id"]]["state"], "updated")
    check("…and the table still matches the parameters read from it (not swapped)",
          c.get(f"{base}/ccm").json()["ccm"]["tables"][0]["md"] == t["md"], True)
    reply["ccm"] = json.loads(json.dumps(FIRST))
    reply["ccm"]["areas"][0]["parameters"][0] = P("p1", "Return", 5)
    select("Cashflow.xlsx")
    r, ev = run(c, base, "?mode=add")
    d_add = draft()
    check("reading it again replaces ITS table", len(d_add["tables"]), 1)
    check("with the revised content", "5.0%" in d_add["tables"][0]["md"] and "7.0%" not in d_add["tables"][0]["md"], True)
    check("the report says updated", [e for e in ev if e.get("type") == "complete"][0]["tables_report"]["updated"],
          ["Cashflow.xlsx"])
    check("the picture sent for an addition carried no tables",
          '"tables"' not in flat(sent[-1][1]["content"]).split("===== NEW DOCUMENTS =====")[0], True)
    check("the earlier run, with the earlier table, is in the history",
          any("7.0%" in (x.get("md") or "") for rec in [
              c.get(f"{base}/extraction/runs/{rr['run_id']}").json()
              for rr in c.get(f"{base}/extraction/runs").json()["runs"] if not rr.get("current")]
              for x in ((rec.get("draft_ccm") or {}).get("tables") or [])), True)

    print("\n-- a second workbook; an addition keeps the first ------------")
    upload("Super fees.xlsx", sheet("Fee 0.85%"))
    c.post(f"{base}/prepare")
    select("Super fees.xlsx")
    nxt = json.loads(json.dumps(reply["ccm"]))
    nxt["documents"].append({"doc_id": "d2", "filename": "Super fees.md"})
    nxt["areas"][0]["parameters"].append(P("p3", "Fee", 0.85, doc="d2"))
    reply["ccm"] = nxt
    r, ev = run(c, base, "?mode=add")
    d_two = draft()
    names = [x["name"] for x in d_two["tables"]]
    check("both workbooks are attached", sorted(names), ["Cashflow.xlsx", "Super fees.xlsx"])
    check("the one not read this time is untouched",
          [x for x in d_two["tables"] if x["name"] == "Cashflow.xlsx"][0]["md"] == d_add["tables"][0]["md"], True)
    rep = [e for e in ev if e.get("type") == "complete"][0]["tables_report"]
    check("the report says added and kept", (rep["added"], rep["kept"]), (["Super fees.xlsx"], ["Cashflow.xlsx"]))
    fees = [x for x in d_two["tables"] if x["name"] == "Super fees.xlsx"][0]
    check("each table finds only its own parameters",
          ([p["param_id"] for p in ccm_tables.linked_params(d_two, fees)],
           sorted(p["param_id"] for p in ccm_tables.linked_params(
               d_two, [x for x in d_two["tables"] if x["name"] == "Cashflow.xlsx"][0]))),
          (["p3"], ["p1", "p2"]))
    check("in the prompt, each block lists its own parameters",
          "Fee [Alex] (p3)" in ccm_tables.for_prompt(d_two)[1], True)

    print("\n-- a workbook no longer in the case --------------------------")
    c.delete(f"{base}/prepared", params={"id": "Super fees.xlsx"})
    c.put(f"{base}/ccm", json={"ccm": d_two})
    st = c.get(f"{base}/ccm").json()["tables_meta"]["state"]
    check("it says removed (the table is kept until the person removes it)",
          st[fees["table_id"]]["state"], "removed")

# ------------------------------------------------------------ pure checks ------
print("\n-- the size budget: a table is left out whole, and named -------")
big = {"subjects": [], "documents": [], "areas": [], "tables": [
    {"table_id": "t_a", "name": "small.xlsx", "rendered": "small.md", "doc_id": None, "md": "| a |\n" * 20},
    {"table_id": "t_b", "name": "huge.xlsx", "rendered": "huge.md", "doc_id": None, "md": "| " + "9 " * 4000 + "|\n" * 5},
    {"table_id": "t_c", "name": "tiny.xlsx", "rendered": "tiny.md", "doc_id": None, "md": "| c |"},
]}
b = ccm_tables.budget(big, limit=2000)
check("the small ones fit, the huge one does not", (b["included"], [o["table_id"] for o in b["omitted"]]),
      (["t_a", "t_c"], ["t_b"]))
slim, block = ccm_tables.for_prompt(big, limit=2000)
check("the omitted table's rows are not in the text at all (never half a table)", "9 9 9" in block, False)
check("it is named as not included", "huge.xlsx" in block and "Not included" in block, True)
check("and the index says so", [t["full_table"] for t in slim["tables"] if t["table_id"] == "t_b"][0].startswith("NOT INCLUDED"), True)
check("the ones that fit are there whole", "| a |" in block and "| c |" in block, True)

print("\n-- state of a table against the case --------------------------")
tb = {"tables": [{"table_id": "t_1", "rel_path": "x.xlsx", "src_hash": "h1", "prepared_at": "T1"},
                 {"table_id": "t_2", "rel_path": "y.xlsx", "src_hash": "h2", "prepared_at": "T1"},
                 {"table_id": "t_3", "rel_path": "z.xlsx", "src_hash": None, "prepared_at": "T1"}]}
man = {"items": [{"id": "x.xlsx", "ok": True, "src_hash": "h1", "prepared_at": "T1"},
                 {"id": "y.xlsx", "ok": True, "src_hash": "CHANGED", "prepared_at": "T2"},
                 {"id": "z.xlsx", "ok": True, "src_hash": None, "prepared_at": "T9"}]}
s = ccm_tables.state_of(tb, man)
check("same content -> current", s["t_1"]["state"], "current")
check("different content -> updated", s["t_2"]["state"], "updated")
check("no hash on either side: a newer prepare counts as updated", s["t_3"]["state"], "updated")
check("not in the manifest -> removed", ccm_tables.state_of(tb, {"items": []})["t_1"]["state"], "removed")

print("\n-- the model never sees the section ---------------------------")
check("strip_internal removes it from the existing picture",
      "tables" in extension.strip_internal({"areas": [], "tables": [{"table_id": "t"}], "_version": 3}), False)

print(f"\n{PASS} passed, {FAIL} failed")
raise SystemExit(1 if FAIL else 0)
