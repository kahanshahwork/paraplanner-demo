"""
The app's calculator. The model says which sum is needed and where each input came from;
this file does the arithmetic, with the figures the dated rules in the kit state.

NOTHING HERE HOLDS A RATE, CAP OR THRESHOLD. Every one is read from `2_knowledge/rules.json`
inside the drafting kit, for the financial year the sum is about. A year the rules do not
hold gives no result, and so does a missing input: blank is never zero.

AN INPUT MUST BE IN WHAT WAS SUPPLIED. A number the model puts forward is looked for in the
text it was given; one that is not there is treated as missing. The only exception is an
amount that is the adviser's to decide, which may be worked as an example and is then
labelled as an example wherever it goes.

Long-term projections are not done here.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Optional

RUN = (
    "=== RUN: CALCULATIONS ===\n"
    "Write no document. You do no arithmetic. Say which sums this advice needs, give the inputs "
    "for each, and list the money the advice moves. The app does every sum.\n\n"
    "Sums the app can do, with the inputs each takes (a * marks an amount that is the adviser's to "
    "decide):\n"
    "- income_tax: taxable_income\n"
    "- concessional_contribution (salary sacrifice or a deducted personal contribution): "
    "taxable_income (before this contribution), contribution*, employer_contributions, "
    "other_concessional, unused_cap_available, total_super_balance_30_june, div293_income\n"
    "- concessional_cap: employer_contributions, salary_sacrifice, personal_deductible, "
    "unused_cap_available, total_super_balance_30_june\n"
    "- non_concessional_cap: age, total_super_balance_30_june, bring_forward_already_triggered "
    "(true or false), already_contributed_this_year, proposed_amount*\n"
    "- fee_comparison: balance, current (a list of {name, percent, dollars}), proposed (the same). "
    "percent is a yearly percentage of the balance, dollars a yearly amount.\n\n"
    "Each input is {\"value\": number, \"per\": \"year|month|fortnight|week\" (only for a regular "
    "amount; give the value as stated), \"source\": the words or document it came from}. A figure "
    "that is not stated is left out: never estimate it, never put 0 for a blank. Where an amount the "
    "adviser must decide is not decided and an example would help them decide, give it with "
    "\"example\": true.\n"
    "Each sum also has: id (short and unique), type, for (the person or couple), "
    "year (financial year as 2026-27), purpose (one line).\n\n"
    "MONEY: list each pot of money that advice draws on and every movement the advice and the "
    "adviser's directions make, including those already done that use the same money. Give each pot "
    "the amount it holds now, or for money still expected from outside the amount expected, leaving amount "
    "out where it is not stated; do not also list as a movement what you gave as a pot's amount. A "
    "movement's from and to name a pot where it is one; otherwise say plainly where the money comes "
    "from or goes. Give movements in the order they happen. Record what is directed even where the "
    "figures do not fit together.\n\n"
    'Return only JSON: {"calculations": [{"id": "", "type": "", "for": "", "year": "", "purpose": "", '
    '"inputs": {}}], "money": {"pots": [{"name": "", "amount": 0, "source": ""}], "movements": '
    '[{"from": "", "to": "", "amount": 0, "when": "", "what": ""}]}}'
)

_PER = {"year": 1, "month": 12, "fortnight": 26, "week": 52}
_NUMBER = re.compile(r"(\d[\d,]*(?:\.\d+)?)(\s?(?:k|m|thousand|million)\b)?", re.I)


class Unknown(ValueError):
    """No result can be given; the message says what is missing."""


# ----------------------------------------------------------------- the rules ---
_RULES = re.compile(r"### FILE: [^\n]*/rules\.json\n\n(.*?)\n\n─{20,}", re.S)


def rules_from_prompt(prompt: str) -> dict[str, dict]:
    """Every dated rule in the kit, by reference. Empty where the kit carries none."""
    m = _RULES.search(prompt or "")
    if not m:
        return {}
    try:
        got = json.loads(m.group(1))
    except ValueError:
        return {}
    return {r["ref"]: r for v in got.values() if isinstance(v, list)
            for r in v if isinstance(r, dict) and r.get("ref")}


def current_year(today: Optional[date] = None) -> str:
    d = today or date.today()
    start = d.year if d.month >= 7 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def _value(rules: dict, ref: str, year: str) -> dict:
    rule = rules.get(ref)
    if not rule:
        raise Unknown(f"the dated rules hold no rule {ref}")
    if str(rule.get("status", "CONFIRMED")) != "CONFIRMED":
        raise Unknown(f"the figure for {rule.get('topic', ref).lower()} is not confirmed")
    if rule.get("applies_to") in (year, "structural"):
        return rule.get("value") or {}
    prior = (rule.get("prior_years") or {}).get(year)
    if isinstance(prior, dict):
        return prior
    raise Unknown(f"the dated rules hold no {rule.get('topic', ref).lower()} for {year}")


def _need(value: dict, key: str, what: str, year: str):
    if not isinstance(value, dict) or value.get(key) is None:
        raise Unknown(f"the dated rules hold no {what} for {year}")
    return value[key]


# ----------------------------------------------------------------- the inputs ---
def numbers_in(text: str) -> set[float]:
    """Every number the supplied text states, with 180k and $2 million read in full."""
    out: set[float] = set()
    for n, unit in _NUMBER.findall(text or ""):
        try:
            v = float(n.replace(",", ""))
        except ValueError:
            continue
        out.add(round(v, 6))
        u = unit.strip().lower()
        if u:
            out.add(round(v * (1_000 if u in ("k", "thousand") else 1_000_000), 6))
    return out


class _Inputs:
    def __init__(self, raw: dict, held: set[float]):
        self.raw, self.held = raw if isinstance(raw, dict) else {}, held
        self.used: list[dict] = []
        self.example = False

    def number(self, name: str, *, required: bool = True, decision: bool = False) -> Optional[float]:
        got = self.raw.get(name)
        if not isinstance(got, dict) or got.get("value") in (None, ""):
            if required:
                raise Unknown(f"{_words(name)} is not stated")
            return None
        try:
            value = float(str(got["value"]).replace(",", "").replace("$", "").strip())
        except ValueError:
            raise Unknown(f"{_words(name)} is not a number") from None
        if value < 0:
            raise Unknown(f"{_words(name)} is below zero")
        example = bool(got.get("example")) and decision
        if not example and value and round(value, 6) not in self.held:
            raise Unknown(f"{_words(name)} of {value:,.2f} is not stated in what was supplied")
        per = str(got.get("per") or "year").lower()
        if per not in _PER:
            raise Unknown(f"{_words(name)} is stated per {per}, which is not handled")
        yearly = value * _PER[per]
        self.example = self.example or example
        source = str(got.get("source") or "").strip()[:300]
        shown = f"{_num(value)} a {per}" if per != "year" else _num(value)
        self.used.append({"name": _words(name), "value": shown,
                          "source": "Example only, not decided" if example else source})
        return yearly


def _words(name: str) -> str:
    return name.replace("_", " ")


def _num(v: float) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".")


def _money(v: float) -> str:
    sign = "-" if v < -0.004 else ""
    v = abs(round(v, 2))
    return f"{sign}${v:,.0f}" if v == int(v) else f"{sign}${v:,.2f}"


def _pct(v: float) -> str:
    return f"{v * 100:.4f}".rstrip("0").rstrip(".") + "%"


# ------------------------------------------------------------------ the sums ---
def _tax(rules: dict, year: str, income: float) -> tuple[float, float, str]:
    """(income tax, Medicare levy, working)."""
    v = _value(rules, "R-016", year)
    brackets = _need(v, "brackets", "tax brackets", year)
    levy_rate = _need(v, "medicare_levy_rate", "Medicare levy rate", year)
    for b in sorted(brackets, key=lambda b: b["from"], reverse=True):
        floor = b["from"] - 1 if b["from"] else 0
        if income > floor:
            tax = b["base_tax"] + b["rate"] * (income - floor)
            working = f"{_money(b['base_tax'])} + {_pct(b['rate'])} of {_money(income - floor)}"
            return tax, income * levy_rate, working
    return 0.0, income * levy_rate, "below the first taxed bracket"


_TAX_BASIS = ("Resident for the full year. Before tax offsets, the Medicare levy surcharge and any "
              "low-income reduction of the Medicare levy.")


def _income_tax(rules, year, inp):
    income = inp.number("taxable_income")
    tax, levy, working = _tax(rules, year, income)
    return {"results": [("Income tax", _money(tax)), ("Medicare levy", _money(levy)),
                        ("Total", _money(tax + levy))],
            "working": [f"Income tax on {_money(income)}: {working} = {_money(tax)}",
                        f"Medicare levy on {_money(income)} = {_money(levy)}"],
            "basis": _TAX_BASIS, "rules": ["R-016"]}


def _cap_room(rules, year, used: float, inp) -> tuple[float, float, list[str], list[str]]:
    """(cap, unused amount added, working, notes)."""
    cap = _need(_value(rules, "R-001", year), "basic_cap", "concessional cap", year)
    extra, notes = 0.0, []
    working = [f"Concessional cap for {year}: {_money(cap)}"]
    unused = inp.number("unused_cap_available", required=False)
    if unused:
        limit = _need(_value(rules, "R-003", year), "tsb_threshold", "carry-forward limit", year)
        tsb = inp.number("total_super_balance_30_june", required=False)
        if tsb is None:
            notes.append("Unused cap from earlier years is not counted: the total super balance at "
                         "the last 30 June is not stated.")
        elif tsb >= limit:
            notes.append(f"Unused cap cannot be used: the balance is not below {_money(limit)}.")
        else:
            extra = unused
            working.append(f"Unused cap from earlier years: {_money(unused)} "
                           f"(balance {_money(tsb)} is below {_money(limit)})")
    working.append(f"Already counting toward the cap: {_money(used)}")
    return cap, extra, working, notes


def _concessional_cap(rules, year, inp):
    parts = [inp.number(k) for k in ("employer_contributions", "salary_sacrifice", "personal_deductible")]
    used = sum(parts)
    cap, extra, working, notes = _cap_room(rules, year, used, inp)
    room = cap + extra - used
    results = [("Cap for the year", _money(cap + extra)), ("Already used", _money(used)),
               ("Room left" if room >= 0 else "Over the cap by", _money(abs(room)))]
    working.append(f"{_money(cap + extra)} - {_money(used)} = {_money(room)}")
    return {"results": results, "working": working, "basis": " ".join(notes), "rules": ["R-001", "R-003"]}


def _concessional_contribution(rules, year, inp):
    income = inp.number("taxable_income")
    amount = inp.number("contribution", decision=True)
    if amount > income:
        raise Unknown("the contribution is more than the taxable income")
    employer = inp.number("employer_contributions")
    other = inp.number("other_concessional", required=False) or 0.0
    cap, extra, working, notes = _cap_room(rules, year, employer + other, inp)
    room = cap + extra - employer - other
    if amount > room + 0.004:
        raise Unknown(f"the contribution of {_money(amount)} is more than the cap room of "
                      f"{_money(max(room, 0))}, so the simple tax comparison does not apply")
    v = _value(rules, "R-004", year)
    rate = _need(v, "contributions_tax_rate", "contributions tax rate", year)
    d293 = _need(v, "division_293", "Division 293 rule", year)
    threshold, more = d293["income_threshold"], d293["additional_tax_rate"]
    stated = inp.number("div293_income", required=False)
    total = (stated if stated is not None else income - amount) + employer + other + amount
    above = max(0.0, total - threshold)
    over = min(employer + other + amount, above) - min(employer + other, above)
    extra_tax = over * more
    if stated is None:
        notes.append("Division 293 is tested on taxable income plus concessional contributions; "
                     "other items in that income test are not stated.")
    listo = v.get("listo") or {}
    if income - amount <= (listo.get("adjusted_taxable_income_threshold") or 0):
        notes.append("The low income super tax offset may return some of the tax paid in the fund; "
                     "it is not counted here.")
    before_tax, before_levy, _ = _tax(rules, year, income)
    after_tax, after_levy, _ = _tax(rules, year, income - amount)
    before, after = before_tax + before_levy, after_tax + after_levy
    saved = before - after
    fund = amount * rate + extra_tax
    net = saved - fund
    working += [f"Tax and Medicare levy on {_money(income)} = {_money(before)}",
                f"Tax and Medicare levy on {_money(income - amount)} = {_money(after)}",
                f"Personal tax saved: {_money(before)} - {_money(after)} = {_money(saved)}",
                f"Tax in the fund: {_money(amount)} x {_pct(rate)} = {_money(amount * rate)}"]
    if extra_tax:
        working.append(f"Division 293: {_money(over)} x {_pct(more)} = {_money(extra_tax)}")
    working.append(f"Net tax saving: {_money(saved)} - {_money(fund)} = {_money(net)}")
    table = [["Each year", "Without it", "With it", "Difference"],
             ["Taxable income", _money(income), _money(income - amount), _money(-amount)],
             ["Income tax and Medicare levy", _money(before), _money(after), _money(after - before)],
             ["Tax on the contribution in the fund", _money(0), _money(fund), _money(fund)],
             ["Total tax", _money(before), _money(after + fund), _money(after + fund - before)],
             ["Added to super after tax", _money(0), _money(amount - fund), _money(amount - fund)],
             ["Income left after tax", _money(income - before), _money(income - amount - after),
              _money(saved - amount)]]
    return {"table": table, "results": [("Contribution", _money(amount)), ("Tax without it", _money(before)),
                        ("Tax with it", _money(after)), ("Personal tax saved", _money(saved)),
                        ("Tax paid in the fund", _money(fund)), ("Net tax saving for the year", _money(net)),
                        ("Added to super after tax", _money(amount - fund)),
                        ("Change in take-home pay", _money(saved - amount)),
                        ("Cap room left after it", _money(room - amount))],
            "working": working, "basis": " ".join([_TAX_BASIS, *notes]),
            "rules": ["R-001", "R-003", "R-004", "R-016"]}


_TIER = re.compile(r"^tsb_(?:under_(\d+)|(\d+)_to_under_(\d+)|(\d+)_and_over)$")


def _non_concessional_cap(rules, year, inp):
    age = inp.number("age")
    tsb = inp.number("total_super_balance_30_june")
    v = _value(rules, "R-002", year)
    standard = _need(v, "standard_cap", "non-concessional cap", year)
    limit = v.get("tsb_eligibility_threshold")
    if isinstance(limit, str):
        ref = re.match(r"\{(R-\d+)\.(\w+)\}", limit)
        limit = _need(_value(rules, ref.group(1), year), ref.group(2), "balance limit", year) if ref else None
    if limit is None:
        raise Unknown(f"the dated rules hold no balance limit for {year}")
    already = inp.number("already_contributed_this_year", required=False)
    proposed = inp.number("proposed_amount", required=False, decision=True)
    triggered = inp.raw.get("bring_forward_already_triggered")
    triggered = triggered.get("value") if isinstance(triggered, dict) else triggered
    working = [f"Standard cap for {year}: {_money(standard)}",
               f"Total super balance at the last 30 June: {_money(tsb)}"]
    notes = []
    if tsb >= limit:
        cap, years = 0.0, 0
        working.append(f"The balance is at or above {_money(limit)}, so the cap is nil")
    elif triggered is True or str(triggered).lower() == "true":
        raise Unknown("a bring-forward is already running; its remaining room comes from the fund's "
                      "or the ATO's record")
    elif age >= 75:
        raise Unknown("the person is 75 or over; contribution eligibility needs checking first")
    else:
        cap, years = None, None
        for key, tier in (v.get("bring_forward_tiers") or {}).items():
            m = _TIER.match(key)
            if not m:
                continue
            under, low, high, over = m.groups()
            if (under and tsb < float(under)) or (low and float(low) <= tsb < float(high)) \
                    or (over and tsb >= float(over)):
                cap, years = tier["cap_across_period"], tier["years"]
        if cap is None:
            raise Unknown(f"the dated rules hold no bring-forward levels for {year}")
        if str(triggered).lower() != "false":
            notes.append("Assumes no bring-forward is already running. Check this before contributing.")
        working.append(f"Most that can go in using bring-forward: {_money(cap)} over {years} year(s)")
    results = [("Standard cap", _money(standard)), ("Most now, using bring-forward", _money(cap)),
               ("Years it covers", str(years))]
    if already:
        cap = max(0.0, cap - already)
        results.append(("Already contributed this year", _money(already)))
        results.append(("Room left now", _money(cap)))
    if proposed is not None:
        results.append(("Proposed", _money(proposed)))
        results.append(("Within the limit" if proposed <= cap else "Over the limit by",
                        "Yes" if proposed <= cap else _money(proposed - cap)))
    return {"results": results, "working": working, "basis": " ".join(notes), "rules": ["R-002", "R-070"]}


def _fee_comparison(rules, year, inp):
    balance = inp.number("balance")
    totals, results, working = {}, [], []
    for side, label in (("current", "Now"), ("proposed", "Proposed")):
        rows = inp.raw.get(side)
        if not isinstance(rows, list) or not rows:
            raise Unknown(f"the {side} fees are not stated")
        total = 0.0
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or "Fee")[:80]
            one = _Inputs(row, inp.held)
            percent, dollars = one.number("percent", required=False), one.number("dollars", required=False)
            if percent is None and dollars is None:
                raise Unknown(f"the amount of the fee '{name}' is not stated")
            cost = balance * (percent or 0) / 100 + (dollars or 0)
            bits = []
            if percent is not None:
                bits.append(f"{_num(percent)}% of {_money(balance)}")
            if dollars is not None:
                bits.append(_money(dollars))
            working.append(f"{label}, {name}: {' + '.join(bits)} = {_money(cost)}")
            inp.used += [{**u, "name": f"{label.lower()} {name}, {u['name']}"} for u in one.used]
            total += cost
        totals[side] = total
        results.append((f"{label}, cost a year", _money(total)))
    gap = totals["proposed"] - totals["current"]
    results.append(("Proposed costs more a year" if gap > 0 else "Proposed saves a year", _money(abs(gap))))
    table = [["Each year", "Now", "Proposed", "Difference"],
             ["Fees", _money(totals["current"]), _money(totals["proposed"]), _money(gap)]]
    return {"table": table, "results": results, "working": working, "rules": [],
            "basis": "Flat yearly percentages and dollar amounts on the balance shown. Tiered fees, "
                     "caps, rebates and transaction costs are included only where given as amounts."}


SUMS = {"income_tax": ("Income tax", _income_tax),
        "concessional_contribution": ("Before-tax contribution", _concessional_contribution),
        "concessional_cap": ("Concessional cap room", _concessional_cap),
        "non_concessional_cap": ("After-tax contribution limit", _non_concessional_cap),
        "fee_comparison": ("Fee comparison", _fee_comparison)}


def parse(text: str) -> dict:
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        got = json.loads(body[body.find("{"):body.rfind("}") + 1])
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def work_out(requests: list, rules: dict, supplied: str, today: Optional[date] = None) -> list[dict]:
    """One record per sum asked for: its results and working, or why there are none."""
    held, out = numbers_in(supplied), []
    for n, req in enumerate((requests or [])[:40], 1):
        if not isinstance(req, dict) or req.get("type") not in SUMS:
            continue
        label, fn = SUMS[req["type"]]
        year = str(req.get("year") or "").strip() or current_year(today)
        inp = _Inputs(req.get("inputs"), held)
        rec = {"id": str(req.get("id") or f"c{n}")[:40], "type": req["type"], "title": label,
               "for": str(req.get("for") or "")[:200], "year": year,
               "purpose": str(req.get("purpose") or "")[:300]}
        try:
            got = fn(rules, year, inp)
            rec.update(state="done", example=inp.example, results=[list(r) for r in got["results"]],
                       working=got["working"], basis=got["basis"], table=got.get("table"),
                       rules=[{"ref": r, "topic": rules[r].get("topic"),
                               "checked": (rules[r].get("source") or {}).get("verified_on")}
                              for r in got["rules"] if r in rules])
        except Unknown as exc:
            rec.update(state="unknown", why=str(exc))
        except (KeyError, TypeError, ValueError):
            rec.update(state="unknown", why="the rule or an input is not in a form that can be worked")
        rec["inputs"] = inp.used
        out.append(rec)
    return out


def block(calcs: list[dict]) -> str:
    """What the writer is handed."""
    if not calcs:
        return ""
    lines = ["=== FIGURES WORKED OUT BY THE APP ===",
             "The app did these sums from the dated rules and the inputs shown. They are the calculated "
             "results your instructions speak of: use each figure exactly, with its basis, wherever it "
             "belongs, and show both positions where it compares two. A figure marked EXAMPLE rests on "
             "an amount the adviser has not decided: show it only as an example, say so, and raise the "
             "decision. Where a sum could not be done, say the figure is not yet calculated and raise "
             "what is missing."]
    for c in calcs:
        head = f"- {c['title']} for {c['for'] or 'the client'}, {c['year']}" + (" (EXAMPLE)" if c.get("example") else "")
        if c["state"] != "done":
            lines.append(f"{head}: NOT DONE, {c['why']}.")
            continue
        lines.append(head + ":")
        lines += [f"    {k}: {v}" for k, v in c["results"]]
        if c.get("table"):
            head, *rows = c["table"]
            if c.get("example"):
                head = [f"{head[0]} (example)", *head[1:]]
            lines.append("    Show this table in the strategy it belongs to, exactly as given, then its basis:")
            lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
            lines += ["| " + " | ".join(row) + " |" for row in rows]
        lines.append("    Inputs: " + "; ".join(f"{i['name']} {i['value']}" for i in c["inputs"]))
        if c.get("basis"):
            lines.append(f"    Basis: {c['basis']}")
    return "\n".join(lines)
