#!/usr/bin/env python3
"""The copyright notice and the policy that ships inside the app must stay right.

    python tests/policy_text_test.py

WHAT THIS GUARDS. The policy (backend/app/legal/terms.md) is the document every
person accepts. It is a legal text: a tidy-up that drops a clause, a placeholder
left in square brackets, a table that loses a column, or a notice that stops
naming the owners would all pass every other test. This one fails on:

  1. the owners, the contact details and the Grievance Officer going missing;
  2. a part (1 to 8) or a clause the notice and the licence depend on going missing;
  3. the eleven prohibited acts shrinking, or the penalty table changing shape;
  4. any "[placeholder]" or "TODO" left in the text;
  5. the plain-text copy for the installer keeping markup, or dropping a table row;
  6. the short notice and the full notice losing their prohibitions;
  7. the text growing past what the Worker will store (60,000 characters).

THIS IS NOT A LEGAL REVIEW. It only proves the text that was approved is the text
that ships. A change to the wording is a change to be reviewed by a lawyer.
"""
import re
import sys

import _paths  # noqa: F401
from app import legal_text as L

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


raw = L.bundled_terms_raw()
title, _, body = raw.partition("\n")

print("\n-- who owns it, and how to reach them ------------------------------")
check("the title", title.strip() == "ParaIQ Copyright and Privacy Policy", title)
check("the holder is both owners", L.COPYRIGHT_HOLDER == "Kahan Shah and Meet Patel", L.COPYRIGHT_HOLDER)
check("the copyright line names them", "Kahan Shah and Meet Patel" in L.copyright_line()
      and "All rights reserved" in L.copyright_line() and "©" in L.copyright_line())
check("the policy opens its Part 2 with the full notice",
      "**© 2026 Kahan Shah and Meet Patel. ParaIQ and all of its parts are protected by copyright. "
      "All rights reserved.**" in body)
for what in ["paraiq.app@gmail.com", "+91 79906 33015", "Ahmedabad", "Grievance Officer"]:
    check(f"contact detail present: {what}", what in body)
check("the effective date is the one given", "Effective from 22 September 2026" in body)

print("\n-- the parts and the clauses other parts rely on --------------------")
heads = re.findall(r"^## (\d+)\. ", body, re.M)
check("parts 1 to 8, in order", heads == [str(i) for i in range(1, 9)], str(heads))
for clause in ["2.1", "2.9", "3.1", "3.4", "3.5", "3.6", "3.7", "4", "5.1", "5.3", "5.5",
               "6.1", "6.2", "6.3", "6.5", "7.1", "7.5", "7.7", "7.8", "7.9", "8.1", "8.2", "8.9"]:
    check(f"clause {clause} is present", re.search(rf"^(\*\*{re.escape(clause)} |## {re.escape(clause)}\. )", body, re.M) is not None)
check("the clauses that point at others still point at real ones",
      "clause 3.4" in body and "clause 3.6" in body and "clause 7.9" in body and "clause 6.2" in body
      and "clause 8.3" in body and "clause 3.1" in body)

print("\n-- the prohibitions and the penalties -------------------------------")
acts = re.findall(r"^\d+\. \*\*", body, re.M)
check("eleven prohibited acts", len(acts) == 11, str(len(acts)))
low = body.lower()
for w in ["reverse engineer", "re-engineer", "decompile", "disassemble", "rebrand", "relabel", "circumvent", "tamper",
          "derivative works", "scrape", "train", "benchmark"]:
    check(f"prohibited: {w}", w in low)
rows = re.findall(r"^\| (63[AB]?|65[AB]) \|", body, re.M)
check("the penalty table lists sections 63, 63A, 63B, 65A, 65B", rows == ["63", "63A", "63B", "65A", "65B"], str(rows))
check("the money figures", "₹50,000 to ₹2,00,000" in body and "₹1,00,000 to ₹2,00,000" in body)

print("\n-- what the app really sends is in the privacy table ----------------")
tbl = body[body.index("**6.2 What we collect.**"):body.index("**6.3 ")]
for cat in ["Licence and contact", "Sign-in details", "Sign-in activity", "Changes made", "Device and installation",
            "Health snapshot", "Usage and performance", "Error reports", "Password-reset requests",
            "Acceptance records", "Support information", "Information you supply"]:
    check(f"6.2 covers: {cat}", f"| {cat}" in tbl)
cols = {len(r.split("|")) for r in tbl.splitlines() if r.startswith("|")}
check("every table row has the same number of columns", len(cols) == 1, str(cols))
check("6.3 says what is never sent",
      all(w in body.split("**6.3 ")[1].split("**6.4")[0] for w in ["client names", "file names", "prompts", "replies"]))

print("\n-- nothing unfinished -----------------------------------------------")
check("no [placeholder] left", re.search(r"\[[^\]\n]{1,60}\]", raw) is None)
check("no TODO or XXX", not re.search(r"TODO|XXX|FIXME|lorem", raw, re.I))
check("it fits what the Worker will store", len(raw) < 60000, str(len(raw)))
check("it is not so short that a clause was lost", len(raw) > 22000, str(len(raw)))
check("the notice shown in the app's other screens is not this text", L.notice()["headline"] == "ParaIQ is proprietary, copyrighted software.")

print("\n-- the plain-text copy for the installer ----------------------------")
plain = L.terms_plain()
check("no markup survives", "**" not in plain and "| ---" not in plain and "\n## " not in plain and "|" not in plain)
check("the headings survive", "4. PROHIBITED ACTS" in plain and "8. GOVERNING LAW" in plain)
check("every penalty row survives", all(f"  {s}\n" in plain for s in ["63", "63A", "63B", "65A", "65B"]))
check("every privacy row survives", plain.count("What it includes:") == 12, str(plain.count("What it includes:")))
check("bullets are drawn as bullets", "  • the source code and the object code;" in plain)
check("it is not truncated", plain.rstrip().endswith("Last updated 19 October 2026."))
check("a table row's text is whole", "Imprisonment of 7 days to 3 years and a fine of ₹50,000 to ₹2,00,000" in plain)

print("\n-- the notice ---------------------------------------------------------")
nb = L.NOTICE_BODY.lower()
check("the full notice forbids each thing the owner listed",
      all(w in nb for w in ["copied", "dissected", "decompiled", "reverse engineered", "rebranded",
                            "break", "bypass", "tamper", "in whole or in part", "documentation"]))
check("it states the law and the penalty", "copyright act, 1957" in nb and "criminal offence" in nb
      and "three years" in nb and "2,00,000" in nb)
ns = L.NOTICE_SHORT.lower()
check("the short notice (the bar) still forbids copying, dissecting, reverse engineering, rebranding",
      all(w in ns for w in ["copied", "dissected", "reverse engineered", "rebranded"]) and "criminal offence" in ns)
check("the short notice really is short", len(L.NOTICE_SHORT) < 260, str(len(L.NOTICE_SHORT)))
check("the installer's text carries the notice first", L.notice_text().startswith(L.NOTICE_HEADLINE))
check("the version of the bundled text is not the old one", L.BUNDLED_VERSION != "bundled-1", L.BUNDLED_VERSION)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  -", f)
sys.exit(1 if FAIL else 0)
