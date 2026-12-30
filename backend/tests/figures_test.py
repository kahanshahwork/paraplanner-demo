"""The calculator, the money check, the standard wording, and a draft that uses all three.

The rules below are made up for the test, so nothing here has to move when a real figure does.
The service's answer is mocked at the router; everything around it is real.
Run:  python tests/figures_test.py
"""
import json
import os
import tempfile
import time
from datetime import date

_TMP = tempfile.mkdtemp(prefix="ppfigures-")
os.environ["PP_DATA_ROOT"] = _TMP
os.environ["PP_DEFAULT_EXTRACTION_MODEL"] = "openrouter:test/default-model"
import _paths  # noqa: F401,E402
import app.core.settings as _boot                      # noqa: E402
import test_activation_support                 # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL", "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)
if str(_boot.DATA_ROOT) != _TMP:
    raise SystemExit(f"refusing to run: DATA_ROOT is {_boot.DATA_ROOT}")

from fastapi.testclient import TestClient                # noqa: E402
from app.main import app                                 # noqa: E402
from app.services import calculator, drafting, money_check, run_gateway, standard_wording  # noqa: E402
from app.services.model_router import router             # noqa: E402
from app.storage.repositories import CCMRepo             # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  - {detail}" if not cond and detail else ""))


def rule(ref, value, **more):
    return {"ref": ref, "topic": f"Test rule {ref}", "applies_to": "2030-31", "status": "CONFIRMED", "value": value, **more}


RULES = {"contributions": [
    rule("R-001", {"basic_cap": 20000}, prior_years={"2029-30": {"basic_cap": 18000}}),
    rule("R-002", {"standard_cap": 80000, "tsb_eligibility_threshold": "{R-070.general_transfer_balance_cap}",
                   "bring_forward_tiers": {"tsb_under_800000": {"cap_across_period": 240000, "years": 3},
                                           "tsb_800000_to_under_900000": {"cap_across_period": 160000, "years": 2},
                                           "tsb_900000_to_under_1000000": {"cap_across_period": 80000, "years": 1},
                                           "tsb_1000000_and_over": {"cap_across_period": 0, "years": 0}}}),
    rule("R-003", {"tsb_threshold": 300000}),
    rule("R-004", {"contributions_tax_rate": 0.1, "division_293": {"income_threshold": 200000, "additional_tax_rate": 0.1}}),
    rule("R-016", {"medicare_levy_rate": 0.02, "brackets": [
        {"from": 0, "to": 10000, "rate": 0, "base_tax": 0}, {"from": 10001, "to": 50000, "rate": 0.2, "base_tax": 0},
        {"from": 50001, "to": None, "rate": 0.4, "base_tax": 8000}]}),
    rule("R-070", {"general_transfer_balance_cap": 1000000}),
]}
KIT = "### FILE: 2_knowledge/rules.json\n\n" + json.dumps(RULES, indent=1) + "\n\n" + "─" * 78 + "\n\n"
WORDS = {"entries": [
    {"id": "A", "status": "approved", "what_it_is": "Money is moved.", "benefits": ["Lower tax.", "More saved."],
     "risks": ["It is locked away.", "Rules change."]},
    {"id": "B", "status": "awaiting", "benefits": ["Not yet."]}]}
KIT_WITH_WORDS = KIT + "### FILE: 2_knowledge/standard_wording.json\n\n" + json.dumps(WORDS) + "\n\n" + "─" * 78 + "\n\n"
TODAY = date(2030, 9, 1)


def given(value, **more):
    return {"value": value, "source": "the file", **more}


def one(kind, inputs, supplied, **more):
    rules = calculator.rules_from_prompt(KIT)
    return calculator.work_out([{"type": kind, "for": "x", "inputs": inputs, **more}], rules, supplied, TODAY)[0]


def got(c):
    return dict(c.get("results") or [])


print("\n-- the calculator --")
check("the rules are read out of the kit", len(calculator.rules_from_prompt(KIT)) == 6)
c = one("concessional_contribution", {"taxable_income": given(90000), "contribution": given(10000),
        "employer_contributions": given("9,000")}, "salary $90k, sacrifice $10,000, employer $9,000")
r = got(c)
check("salary sacrifice: tax with and without, in the fund, and take home",
      c["state"] == "done" and r["Personal tax saved"] == "$4,200" and r["Tax paid in the fund"] == "$1,000"
      and r["Net tax saving for the year"] == "$3,200" and r["Change in take-home pay"] == "-$5,800"
      and r["Cap room left after it"] == "$1,000", str(c))
shown = calculator.block([c])
check("the contribution is handed over as a without/with table",
      "| Each year | Without it | With it | Difference |" in shown and "| Total tax |" in shown
      and money_check.totals(shown) == [], shown)
c = one("concessional_contribution", {"taxable_income": given(300000), "contribution": given(10000),
        "employer_contributions": given(5000)}, "300000 10000 5000")
check("a high income pays the extra contributions tax", got(c)["Tax paid in the fund"] == "$2,000", str(c))
c = one("concessional_contribution", {"taxable_income": given(90000), "contribution": given(15000),
        "employer_contributions": given(9000)}, "90000 15000 9000")
check("over the cap there is no saving figure", c["state"] == "unknown" and "cap room" in c["why"], str(c))
c = one("concessional_contribution", {"taxable_income": given(90000), "contribution": given(10000),
        "employer_contributions": given(9000)}, "90000 10000")
check("an input that was never supplied is not used", c["state"] == "unknown" and "not stated" in c["why"], str(c))
c = one("concessional_contribution", {"taxable_income": given(90000), "contribution": given(11000, example=True),
        "employer_contributions": given(9000)}, "90000 9000")
check("an undecided amount is worked only as a marked example", c["state"] == "done" and c["example"]
      and "(EXAMPLE)" in calculator.block([c]), str(c))
c = one("concessional_cap", {"employer_contributions": given(9000), "salary_sacrifice": given(0),
        "personal_deductible": given(0), "unused_cap_available": given(7000),
        "total_super_balance_30_june": given(250000)}, "9000 7000 250000")
check("unused cap is added below the balance limit", got(c)["Room left"] == "$18,000", str(c))
for tsb, most, years in ((500000, "$240,000", "3"), (850000, "$160,000", "2"), (950000, "$80,000", "1"), (1000000, "$0", "0")):
    c = one("non_concessional_cap", {"age": given(61), "total_super_balance_30_june": given(tsb)}, f"age 61 balance {tsb}")
    check(f"bring-forward at a balance of {tsb}", got(c)["Most now, using bring-forward"] == most and got(c)["Years it covers"] == years, str(c))
c = one("non_concessional_cap", {"age": given(61), "total_super_balance_30_june": given(500000),
        "bring_forward_already_triggered": given(True)}, "61 500000")
check("a bring-forward already running is not guessed at", c["state"] == "unknown", str(c))
c = one("concessional_cap", {"employer_contributions": given(1), "salary_sacrifice": given(0),
        "personal_deductible": given(0)}, "1", year="2029-30")
check("an earlier year uses that year's cap", got(c)["Cap for the year"] == "$18,000", str(c))
c = one("income_tax", {"taxable_income": given(90000)}, "90000", year="2027-28")
check("a year the rules do not hold gives nothing", c["state"] == "unknown", str(c))
c = one("fee_comparison", {"balance": given(400000), "current": [{"name": "admin", "percent": given(1)}],
        "proposed": [{"name": "admin", "percent": given(0.5)}, {"name": "member", "dollars": given(20, per="month")}]},
        "balance 400,000 fee 1% or 0.5% plus $20 a month")
check("fees are compared by the year", got(c)["Proposed saves a year"] == "$1,760", str(c))

print("\n-- does the money add up --")
money = {"pots": [{"name": "Sale of the shop", "amount": 500000}, {"name": "Super", "amount": 100000}],
         "movements": [{"from": "Sale of the shop", "to": "Super", "amount": 300000, "what": "into super"},
                       {"from": "Sale of the shop", "to": "home loan", "amount": 250000, "what": "repay the loan"},
                       {"from": "Super", "to": "pension", "amount": 400000, "what": "start a pension"}]}
found = money_check.pots(money)
check("one pot spent twice is found, and money that arrived counts",
      len(found) == 1 and "short by $50,000" in found[0]["what"], str(found))
check("money that fits says nothing", money_check.pots({"pots": money["pots"], "movements": money["movements"][:1]}) == [])
found = money_check.pots({"pots": [{"name": "Trust"}], "movements": [{"from": "Trust", "to": "out", "amount": 10}]})
check("a pot with no amount is said to be unchecked", found and found[0]["level"] == "good", str(found))
table = "## Costs\n\n| Item | Yearly |\n|--|--|\n| A | $1,000 |\n| B | $2,500 |\n| Total | $3,000 |\n"
found = money_check.totals(table)
check("a total that is not the sum of its rows is found", found and "$3,500" in found[0]["what"], str(found))
check("a right total says nothing", money_check.totals(table.replace("$3,000", "$3,500")) == [])

print("\n-- standard wording --")
entries = standard_wording.from_prompt(KIT_WITH_WORDS)
check("only approved wording is used", list(entries) == ["A"], str(entries))
doc, used, unknown = standard_wording.expand(
    "| Benefit | • Your own point.<br>• {{SW:A:benefits}} |\n- {{SW:A:risks:-2}}\n{{SW:B:benefits}}", entries)
check("points go in one to a line, in a cell or a list, and left-out ones stay out",
      doc == "| Benefit | • Your own point.<br>• Lower tax.<br>• More saved. |\n- It is locked away.\n", repr(doc))
check("a marker that names nothing is taken out and reported", unknown == ["B:benefits"], str(unknown))

print("\n-- a draft --")
DOC = "# Statement of Advice\n\n## Strategy\n\nYou sacrifice $10,000 and save $3,200.\n\n- {{SW:A:risks}}"
TRACE = {"money": {"pots": [{"name": "Savings", "amount": 5000}],
                   "movements": [{"from": "Savings", "to": "super", "amount": 10000, "what": "contribute"}]}}
REPLY = DOC + "\n===ISSUE_SUMMARY===\n\n===TRACE===\n" + json.dumps(TRACE)
PLAN = {"calculations": [{"id": "s", "type": "concessional_contribution", "for": "Morgan", "inputs": {
    "taxable_income": given(90000), "contribution": given(10000), "employer_contributions": given(9000)}}],
    "money": {"pots": [], "movements": []}}
sent, plan_reply = [], [json.dumps(PLAN)]


def fake_stream(**kw):
    sent.append(kw["messages"])
    out = plan_reply[0] if "=== RUN: CALCULATIONS ===" in kw["messages"][-1]["content"] else REPLY
    yield {"type": "delta", "text": out}
    yield {"type": "done", "text": out, "tokens_in": 10, "tokens_out": 5, "finish_reason": "stop"}


router.stream = fake_stream
run_gateway.system_prompt = lambda purpose: KIT_WITH_WORDS
calculator.current_year = lambda today=None: "2030-31"
CCM = {"ccm_version": "0.1", "subjects": [{"subject_id": "s1", "role": "client", "display_name": "Morgan Example"}],
       "areas": [], "narratives": [{"text": "Salary 90000, employer pays 9000, sacrifice 10000."}],
       "observations": [], "documents": []}
D = "/api/drafting"


def draft(c, k):
    did = c.post(f"{D}/drafts", json={"case_id": k}).json()["draft_id"]
    for _ in range(300):
        rec = c.get(f"{D}/drafts/{did}").json()
        if rec["state"] != "running" and not rec.get("progress"):
            return rec
        time.sleep(0.02)
    raise SystemExit("timed out")


with TestClient(app) as c:
    c.post("/api/auth/signup", json={"username": "owner", "password": "owner-password-1", "display_name": "Priya Nair", "firm_name": "F"})
    adv = c.post("/api/advisors", json={"name": "Alex Adviser"}).json()["advisor_id"]
    cid = c.post("/api/clients", json={"display_name": "Morgan Example", "advisor_id": adv}).json()["client_id"]
    k = c.post(f"/api/clients/{cid}/cases", json={"client_id": cid, "year": "2030", "name": "Retirement"}).json()["case_id"]
    team = c.get("/api/auth/teams").json()[0]["team_id"]
    CCMRepo(team).save(cid, k, CCM)

    rec = draft(c, k)
    asked = sent[-1][-1]["content"]
    check("the sums are asked for first, without the kit",
          len(sent) == 2 and "Test rule" not in json.dumps(sent[0]) and "=== RUN: CALCULATIONS ===" in sent[0][-1]["content"])
    check("the writer is handed the app's figures",
          "=== FIGURES WORKED OUT BY THE APP ===" in asked and "Net tax saving for the year: $3,200" in asked, asked[-900:])
    check("the writer is told to write markers", "=== STANDARD WORDING: WRITE THE MARKER ===" in asked)
    check("the working is kept on the draft", rec["calculations"][0]["state"] == "done" and rec["calculations"][0]["working"], str(rec)[:600])
    check("the standard words are in the document", "- It is locked away.\n- Rules change." in rec["document"], rec["document"])
    short = [i for i in rec["issues"] if i["group"] == "Money and figures"]
    check("money the draft spends and does not have is a matter before issue",
          len(short) == 1 and short[0]["level"] == "must" and "Savings is short by $5,000" in short[0]["what"], str(rec["issues"]))

    plan_reply[0] = "not json"
    rec = draft(c, k)
    check("a draft is still written when the sums cannot be read, and says so",
          rec["state"] == "done" and rec["calculations"] == []
          and any("could not work out the figures" in i["title"] for i in rec["issues"]), str(rec)[:900])

    run_gateway.system_prompt = lambda purpose: "A KIT WITH NO RULES"
    sent.clear()
    draft(c, k)
    check("a kit with no rules costs no extra call", len(sent) == 1)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
raise SystemExit(1 if FAIL else 0)
