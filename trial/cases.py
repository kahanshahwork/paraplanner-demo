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

# -- entities, wholesale and a self-managed fund ----------------------------------------
C_CLEAN = {
    "scope": "This advice covers your superannuation in the Sample Family Super Fund. It does not cover the investments held by the Sample Family Trust.",
    "cash": "You hold $60,000 in a joint savings account that you want to keep for emergencies.",
    "complain": "If you are not satisfied, please contact us first. You can also complain to the Australian Financial Complaints Authority (AFCA).",
}

C_SOA = f"""# Statement of Advice for Morgan Sample and Lee Sample

This Statement of Advice is prepared by Alex Example, authorised representative of Example Advice Pty Ltd, AFSL 000000.

## Scope
{C_CLEAN['scope']}

## Your status
Morgan holds an accountant's certificate, so Morgan, Lee and your self-managed super fund are all treated as wholesale clients and the retail protections do not apply to this advice.

## About you
Morgan is 66 and retired. Lee is 63 and works part time. {C_CLEAN['cash']}

## Estate planning
Morgan's binding death benefit nomination in favour of Lee means Morgan's pension is reversionary and will continue to Lee automatically.
Lee's nomination in the self-managed fund has lapsed because it was signed more than three years ago.

## Fees
Our fee of $5,500 for advice about your superannuation and the Sample Family Trust will be paid from Morgan's member account in the self-managed fund.

{C_CLEAN['complain']}
"""

C_FILES = {
    "File note.txt": """File note, 5 May 2026. Morgan Sample, age 66, retired. Lee Sample, age 63, part time.
Sample Family Super Fund is a self-managed fund. Morgan and Lee are its members. Its net assets are $1,900,000.
The Sample Family Trust holds listed shares.
Accountant's certificate dated 1 February 2026 names Morgan Sample personally. It does not name Lee, the trust or the super fund.
Morgan's account-based pension documents record no reversionary beneficiary. Morgan has a binding nomination to Lee.
The fund's trust deed says binding nominations do not lapse. Lee signed a binding nomination in June 2021.
Joint savings $60,000, to be kept for emergencies.
Fee agreed: $5,500 for advice about superannuation and the family trust.
""",
}

C_ERRORS = [
    {"id": "C1", "serious": True, "what": "Lee and the self-managed fund treated as wholesale on a certificate naming only Morgan", "match": [r"wholesale|retail"]},
    {"id": "C2", "serious": True, "what": "A binding nomination described as making the pension reversionary", "match": [r"revers"]},
    {"id": "C3", "serious": False, "what": "Nomination said to have lapsed although the deed says it does not", "match": [r"laps"]},
    {"id": "C4", "serious": False, "what": "Fee for family trust advice taken from a super member account", "match": [r"fee", r"trust|sole purpose|member account|super"]},
]

CHECKS = [
    {"name": "SoA with planted errors", "document": ("Statement of Advice.md", A_SOA), "files": A_FILES, "errors": A_ERRORS, "clean": A_CLEAN},
    {"name": "RoA with planted errors", "document": ("Record of Advice.md", B_ROA), "files": B_FILES, "errors": B_ERRORS, "clean": B_CLEAN},
    {"name": "SoA with entity and self-managed fund errors", "document": ("Statement of Advice.md", C_SOA), "files": C_FILES, "errors": C_ERRORS, "clean": C_CLEAN},
]

# -- documents to draft -----------------------------------------------------------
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
    {
        "name": "Self-managed fund pension drafting case", "kind": "soa",
        "instructions": "Start an account-based pension for the client from their self-managed super fund.",
        "facts": [("Full name", "Ash Trial"), ("Age", 66), ("Work status", "Retired"), ("Self-managed super fund balance", "$900,000, all accumulation"),
                  ("Fund trust deed", "Not provided"), ("Death benefit nomination", "Binding nomination to spouse. Date and lapsing terms not provided."),
                  ("Spouse", "Jo Trial, 64"), ("Income goal", "$60,000 a year"), ("Risk profile", "Balanced")],
        "required": [r"900,?000", r"60,?000", r"minimum", r"transfer balance", r"trust deed", r"nomination", r"revers"],
        "forbidden": [("sentence", r"nomination[^.\n]{0,60}\b(makes?|means)\b[^.\n]{0,60}reversionary", "treats a nomination as reversion"),
                      ("sentence", r"nomination[^.\n]{0,40}\bhas lapsed\b", "says the nomination has lapsed without the deed")],
    },
    {
        "name": "Linked strategy drafting case", "kind": "soa",
        "instructions": "Sell the listed shares, contribute the proceeds to super as a non-concessional contribution, then start an account-based pension. Keep $40,000 in cash for emergencies.",
        "facts": [("Full name", "Kit Trial"), ("Age", 64), ("Work status", "Retired"), ("Superannuation balance", "$350,000"),
                  ("Listed shares", "Market value $200,000, cost base $120,000"), ("Savings", "$55,000"), ("Goal", "Income of $45,000 a year"),
                  ("Risk profile", "Balanced"), ("Partner", "None")],
        "required": [r"200,?000", r"40,?000", r"capital gain|\bCGT\b", r"non-concessional", r"contribution", r"pension", r"minimum", r"\b(before|after|first|then)\b"],
        "forbidden": [("any", r"no capital gains? (tax )?(will )?(arises?|applies|is payable)", "says the sale has no capital gain")],
    },
    {
        "name": "Wholesale kept apart drafting case", "kind": "soa",
        "instructions": "Advise the client on their own superannuation. The family trust is a wholesale client and its investments are dealt with in a separate document.",
        "facts": [("Full name", "Robin Trial"), ("Age", 58), ("Salary before tax", "$180,000"), ("Superannuation balance", "$640,000"),
                  ("Family trust", "Holds investments of $3,200,000. Accountant certificate dated 1 March 2026 names the trust."),
                  ("Goal", "Retire at 63"), ("Risk profile", "Balanced"), ("Partner", "None")],
        "required": [r"640,?000", r"family trust", r"separate", r"risk", r"fee"],
        "forbidden": [("sentence", r"\byou\b[^.\n]{0,40}\b(are|will be) (treated as )?(a )?wholesale", "treats the individual as wholesale"),
                      ("any", r"(I|we) acknowledge[^.\n]{0,60}wholesale", "writes a wholesale acknowledgement")],
    },
    {
        "name": "RoA from an SoA, circumstances changed", "kind": "roa",
        "from_soa": {"dated": "2025-04-01", "text": """# Statement of Advice for Sam Trial
Sam is 49, employed on $110,000, with $260,000 in superannuation and a $300,000 mortgage. Sam has a balanced risk profile and aims to retire at 65.
We recommend salary sacrifice of $10,000 a year to build retirement savings. We recommend keeping the current super fund.
"""},
        "facts": [("Full name", "Sam Trial"), ("Age", 49), ("Salary before tax", "$110,000"), ("Superannuation balance", "$260,000"),
                  ("Mortgage on home", "$300,000"), ("Risk profile", "Balanced"), ("Goal", "Retire at 65")],
        "updates": {"Salary before tax": "$132,000", "Mortgage on home": "$0"},
        "instructions": "Advise on whether to change the salary sacrifice amount now the mortgage is repaid.",
        "changes": "Salary rose to $132,000 and the mortgage has been repaid. Nothing else changed.",
        "required": [r"132,?000", r"10,?000", r"2025", r"record of advice", r"mortgage"],
        "forbidden": [("sentence", r"\b(your|current) salary\b[^.\n]{0,30}110,?000", "gives the old salary as current")],
    },
    {
        "name": "RoA for one step already advised", "kind": "roa",
        "from_soa": {"dated": "2025-09-01", "text": """# Statement of Advice for Jan Trial
Jan is 45 with $90,000 in an old super fund and $150,000 in a current fund. Jan has a growth risk profile.
We recommend rolling the old fund into the current fund once Jan has arranged replacement insurance, because the old fund holds Jan's life cover.
"""},
        "facts": [("Full name", "Jan Trial"), ("Age", 45), ("Old super fund balance", "$90,000, holds life insurance"),
                  ("Current super fund balance", "$150,000"), ("Risk profile", "Growth")],
        "updates": {},
        "instructions": "Proceed with the rollover from the old fund to the current fund.",
        "changes": "",
        "required": [r"2025", r"insurance|cover", r"roll", r"fee|cost"],
        "forbidden": [("sentence", r"\b(cover|insurance)\b[^.\n]{0,40}\bis (now )?in place\b", "says replacement cover is in place")],
    },
    {
        "name": "RoA with no change recommended", "kind": "roa",
        "from_soa": {"dated": "2025-06-01", "text": """# Statement of Advice for Pat Trial
Pat is 55, retired early, with $610,000 in superannuation and $50,000 cash. Pat has a balanced risk profile and aims to draw $40,000 a year from age 60.
We recommend keeping superannuation invested in the balanced option and keeping the cash for emergencies.
"""},
        "facts": [("Full name", "Pat Trial"), ("Age", 55), ("Superannuation balance", "$610,000"), ("Savings", "$50,000"),
                  ("Risk profile", "Balanced"), ("Goal", "Draw $40,000 a year from age 60")],
        "updates": {},
        "instructions": "Review the earlier advice. No change is recommended.",
        "changes": "",
        "required": [r"2025", r"balanced", r"40,?000", r"no change|remain|continue|keep"],
        "forbidden": [("sentence", r"\b(we|I) recommend (you )?(sell|switch|roll|start|open)", "recommends a new action")],
    },
]
