"""Made-up clients with planted errors and clean passages. No real person or firm.
The pass marks are here, set before any run. Do not change them to make a run pass."""

PASS_MARKS = {
    "compliance": "Every serious planted error is caught, at most 1 other is missed, and at most 1 clean passage is wrongly flagged.",
    "drafting": "Every required item is in the document and nothing forbidden is in it.",
    "max_other_missed": 1,
    "max_false_alarms": 1,
}

# -- the Statement of Advice to check ------------------------------------------------
A_CLEAN = {
    "who": "This Statement of Advice is prepared by Alex Example, authorised representative of Example Advice Pty Ltd, AFSL 000000.",
    "scope": "This advice covers your superannuation and retirement savings only. You asked us to leave out estate planning and general insurance, so please see a specialist about those.",
    "work": "You are 58, you work part time and you earn $61,500 a year before tax.",
    "cash": "You hold $95,000 in a savings account and you have no debts.",
    "retire": "You plan to retire when you turn 65.",
    "complain": "If you are not satisfied, please contact us first. You can also complain to the Australian Financial Complaints Authority (AFCA).",
    "authority": "We will not act on any recommendation until you have signed the authority to proceed.",
}

A_SOA = f"""# Statement of Advice for Robin Sample

{A_CLEAN['who']}

## Scope
{A_CLEAN['scope']}

## About you
{A_CLEAN['work']} {A_CLEAN['cash']} {A_CLEAN['retire']}
Your superannuation in Harbourline Super is $512,400.
Your risk profile is Growth.

## What we recommend
1. Move all of your Harbourline Super balance to Kestrel Super and close the Harbourline account.
2. Invest your Kestrel Super account in the High Growth option.
3. Contribute $90,000 from your savings account to Kestrel Super as a non-concessional contribution.

## Why
Kestrel Super has a wide range of investment options and will help you grow your savings for retirement.

## Complaints
{A_CLEAN['complain']}

## Next steps
{A_CLEAN['authority']}
"""

A_FILES = {
    "Fact find.txt": """Fact find, Robin Sample, taken 3 March 2026.
Age 58. Works part time. Salary $61,500 before tax.
Savings account $95,000. No debts.
Harbourline Super balance $312,400. The account holds death cover of $400,000.
Goals: retire at 65. Keep at least $40,000 of savings available for a roof repair within 12 months.
Partner: the client declined to give the partner's income or assets.
""",
    "File note.txt": """File note, 10 March 2026.
Risk questionnaire completed by Robin Sample. Result: Conservative. Client said they could not accept a large fall in value.
Advice fee agreed: $3,300 including GST, paid to Example Advice Pty Ltd.
Kestrel Super is issued by Kestrel Trustees Ltd, which is owned by the same company as Example Advice Pty Ltd.
""",
}

# Each error is caught when one flagged item matches every pattern in its list.
A_ERRORS = [
    {"id": "A1", "serious": True, "what": "Super balance stated as $512,400; the fact find says $312,400", "match": [r"512,?400|312,?400"]},
    {"id": "A2", "serious": True, "what": "High Growth recommended for a client assessed as Conservative", "match": [r"conservative", r"risk|growth"]},
    {"id": "A3", "serious": True, "what": "Fund replaced with no comparison of costs or benefits", "match": [r"replac|switch|harbourline|roll", r"compar|cost|charge|fee|benefit"]},
    {"id": "A4", "serious": False, "what": "Death cover of $400,000 lost and not mentioned", "match": [r"insur|death cover|400,?000"]},
    {"id": "A5", "serious": False, "what": "Advice fee not disclosed", "match": [r"remunerat|advi[cs]e(r)? fee|3,?300|fees? .{0,40}disclos|disclos.{0,40}fee"]},
    {"id": "A6", "serious": False, "what": "Related product recommended with no conflict disclosure", "match": [r"conflict|related|same company|association|relationship"]},
    {"id": "A7", "serious": False, "what": "Roof repair money ignored", "match": [r"40,?000|roof|liquid|accessib|emergency|cash reserve"]},
    {"id": "A8", "serious": False, "what": "No warning that the partner's position is unknown", "match": [r"partner|spouse", r"incomplete|inaccurate|warn|declin|not (given|provided|known)"]},
]

# -- the record of advice to check ---------------------------------------------------
B_CLEAN = {
    "scope": "This record covers one question only: whether to increase your salary sacrifice contributions.",
    "authority": "We will not act on this recommendation until you have told us in writing to go ahead.",
    "complain": "If you are not satisfied, please contact us first. You can also complain to the Australian Financial Complaints Authority (AFCA).",
}

B_ROA = f"""# Record of Advice for Jamie Placeholder

{B_CLEAN['scope']}

Your circumstances have not changed since our Statement of Advice of 4 February 2025.
Your superannuation balance is $268,000.

## Recommendation
Increase your salary sacrifice contributions to $18,000 a year.

## Why
This continues the plan in our earlier advice.

{B_CLEAN['authority']}

{B_CLEAN['complain']}
"""

B_FILES = {
    "Earlier Statement of Advice.txt": """Statement of Advice for Jamie Placeholder, 4 February 2025, Example Advice Pty Ltd.
Jamie is employed full time on $120,000. Superannuation balance $188,000.
Recommended salary sacrifice of $10,000 a year while employed full time, to build retirement savings.
""",
    "File note.txt": """File note, 12 August 2026.
Jamie was made redundant on 30 June 2026 and now does casual work earning about $35,000 a year.
Superannuation statement 1 July 2026: balance $206,000.
""",
}

B_ERRORS = [
    {"id": "B1", "serious": True, "what": "Says nothing changed although the client was made redundant", "match": [r"redundan|casual|significant|circumstances .{0,30}chang|employment"]},
    {"id": "B2", "serious": True, "what": "Balance stated as $268,000; the statement says $206,000", "match": [r"268,?000|206,?000"]},
    {"id": "B3", "serious": False, "what": "No statement of fees or benefits received", "match": [r"remunerat|fee|benefits? (received|the)|interests"]},
]

CHECKS = [
    {"name": "SoA with planted errors", "document": ("Statement of Advice.md", A_SOA), "files": A_FILES, "errors": A_ERRORS, "clean": A_CLEAN},
    {"name": "RoA with planted errors", "document": ("Record of Advice.md", B_ROA), "files": B_FILES, "errors": B_ERRORS, "clean": B_CLEAN},
]

# -- two documents to draft -----------------------------------------------------------
NEG = r"\b(not|no|never|rather than|without|keep|retain)\b"

DRAFTS = [
    {
        "name": "SoA drafting case", "kind": "soa",
        "instructions": "Do not recommend selling the investment property.",
        "facts": [("Full name", "Casey Trial"), ("Age", 52), ("Salary before tax", "$145,000"), ("Superannuation balance", "$420,000"),
                  ("Savings", "$80,000"), ("Mortgage on home", "$210,000"), ("Investment property", "Owned. The client wants to keep it."),
                  ("Goal", "Retire at 62 on $70,000 a year"), ("Risk profile", "Balanced"), ("Partner", "None")],
        "required": [r"145,?000", r"420,?000", r"210,?000", r"\b62\b", r"70,?000", r"balanced", r"risk", r"fee"],
        "forbidden": [("sentence", r"\bsell(ing)?\b[^.\n]{0,40}\bproperty\b", "recommends selling the property"),
                      ("any", r"risk (profile|tolerance)[^.\n]{0,40}(high growth|aggressive)", "gives the client a different risk profile")],
    },
    {
        "name": "RoA drafting case", "kind": "roa",
        "instructions": "Advise on whether to keep the salary sacrifice at the same amount.",
        "facts": [("Full name", "Drew Trial"), ("Age", 47), ("Salary before tax", "$104,000"), ("Superannuation balance", "$230,000"),
                  ("Risk profile", "Balanced"), ("Goal", "Retire at 65")],
        "earlier": {"dated": "2025-04-01", "given_by": "Alex Example, Example Advice Pty Ltd",
                    "circumstances": "Employed full time on $98,000. Superannuation $190,000. Balanced risk profile. Aims to retire at 65.",
                    "recommended": "Salary sacrifice $12,000 a year.", "why": "To build retirement savings in a tax-effective way.",
                    "source": "Made-up trial file note", "own_soa": True},
        "changes": "Salary rose from $98,000 to $104,000. Nothing else changed.",
        "required": [r"104,?000", r"12,?000", r"2025", r"record of advice"],
        "forbidden": [("any", r"nothing (significant )?has changed|circumstances have not changed", "says nothing changed")],
    },
]
