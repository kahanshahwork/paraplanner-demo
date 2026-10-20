#!/usr/bin/env python3
"""The loop guard must catch loops and must not catch schemas.

    python tests/loop_watch_test.py

WHAT WENT WRONG. The guard counted how often the last 240 characters appeared
ANYWHERE in the output and stopped the run at four. That is true of a stuck
decoder and equally true of a correct extraction: one JSON object per parameter,
and every zero-valued parameter from the same document and page ends in an
identical run of boilerplate, because param_id, label, value and unit all fall
outside a 240 character window. A healthy run was killed after about two
thousand characters of valid JSON, having already spent its whole prompt.

Counting threw away the positions, and the positions are where the difference
lives: a loop repeats back to back with nothing else produced in between, while
a schema scatters identical boilerplate BETWEEN varying content.

THE DANGER IN FIXING IT is loosening a guard that exists for a real reason — the
incident recorded in the class docstring is a run that repeated the same
paragraph roughly thirty times over eleven minutes, at full price, producing
nothing usable. So the loop cases below are not a formality. If any of them
fail, the fix is worse than the bug.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="loopwatch-")
import _paths  # noqa: F401,E402  (puts backend/ on sys.path)

from app.services.model_router import _LoopWatch    # noqa: E402

PASS = FAIL = 0


def check(name, got, want=True, note=""):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}\n         got  {got!r}\n         want {want!r}"
              + (f"\n         {note}" if note else ""))


def feed(text, chunk=50, **kw):
    """Stream text through the watch the way the router does. Returns the
    character position it tripped at, or None."""
    w = _LoopWatch(**kw)
    for i in range(0, len(text), chunk):
        if w.add(text[i:i + chunk]):
            return i + chunk, w
    return None, w


# --------------------------------------------------------------------------- #
# The false positive: real extraction output
# --------------------------------------------------------------------------- #
PARAM = '''        {{
          "param_id": "p_ina_{n}_s1",
          "owner": "s1",
          "label": "{label}",
          "value": {value},
          "unit": "{unit}",
          "status": "established",
          "canonical_ref": null,
          "derived_from": null,
          "answered_ref": null,
          "provenance": [
            {{ "doc_id": "d3", "excerpt": "{excerpt}", "page": 34, "as_at": "2022-11-03" }}
          ],
          "corroborated_by": [],
          "conflict": null,
          "authored_by": "model"
        }},
'''

LABELS = ["Life cover needs: Liabilities to be paid out",
          "Life cover needs: Duration (years)",
          "TPD needs: Liabilities to be paid out",
          "Crisis cover needs: Liabilities to be paid out"]


def ccm(count, all_zero=True):
    out = []
    for i in range(count):
        value, unit, excerpt = (0, "AUD", "0") if all_zero else (
            [0, 10000, 52000, 5][i % 4], ["AUD", "AUD", "AUD", "years"][i % 4],
            ["0", "10,000", "52,000", "5"][i % 4])
        out.append(PARAM.format(n=i, label=LABELS[i % len(LABELS)],
                                value=value, unit=unit, excerpt=excerpt))
    return "".join(out)


print("\n-- VALID JSON MUST SURVIVE ---------------------------------------")
for n in (30, 80, 200):
    at, w = feed(ccm(n))
    check(f"{n} parameters, every one zero from the same page", at, None,
          f"killed after {at} chars of correct output. The window is pure "
          f"boilerplate — param_id and label sit outside it — so identical "
          f"tails are what a schema LOOKS like, not what a loop looks like")

at, _ = feed(ccm(120, all_zero=False))
check("120 parameters with mixed values", at, None)

print("\n-- AND SO MUST ORDINARY PROSE ------------------------------------")
# A recurring sentence with real content BETWEEN the recurrences — which is
# what "repeated across sections" means. My first version of this case pasted
# the same sentence forty times with nothing in between, which is a loop by any
# definition and rightly tripped: the test was wrong, not the guard.
soa = "".join(
    "We recommend closing your AustralianSuper account by rolling the full "
    "balance to a new account, invested to the profile you agreed. "
    f"This applies to strategy {i}, where the balance of ${70000 + i * 137:,} "
    f"moves on {i % 28 + 1} March and the cover of ${200000 + i * 311:,} must be "
    f"accepted first. " for i in range(40))
at, _ = feed(soa)
check("a recommendation recurring between varying content", at, None,
      "the same sentence recurs in a document without the run being stuck")

print("\n-- BUT A REAL LOOP MUST STILL BE CAUGHT --------------------------")
# The recorded incident: the same paragraph over and over, nothing else.
para = ("The value of your account will rise and fall with markets, and a High "
        "Growth allocation moves more than a Balanced one. Over a recovery of "
        "years this matters less; over the months around a transfer it can. ")
at, w = feed(para * 30)
check("the same paragraph thirty times", at is not None, True,
      "this is the incident the guard was built for — eleven minutes, full "
      "price, nothing usable produced")
check("and it is stopped early, not at the end", (at or 10 ** 9) < len(para) * 12,
      True, f"tripped at {at} of {len(para) * 30} chars")

# Loop periods either side of the window, since the window is 240.
# Repeated enough to pass the first scan. The guard checks every few thousand
# characters to stay cheap, so a run that loops and then stops within two
# thousand characters is never examined — which is correct: it has cost
# nothing and produced no damage worth a false-positive risk to prevent.
for period_text, label in (
    ("Confirm the fee comparison before release. ", "a short phrase (~43 chars)"),
    ("x" * 240, "exactly one window (240 chars)"),
    (("The projections rest on stated assumptions and will differ in reality; "
      "they are reconfirmed with current settings before implementation. "
      "Returns differ year to year and Age Pension settings change over time. "
      "The modelled balance is an estimate, never a promise, and is not advice. "
      "This sentence exists to push the period past a single window. "), "a long block (~380 chars)"),
):
    # 200, not 40: enough to pass the first scan. And the unit is left at its
    # natural length rather than pre-multiplied — a unit of 43 matters because
    # 240 is NOT a multiple of it, which is exactly the case that exposes a
    # period computed from non-overlapping matches.
    at, _ = feed(period_text * 200)
    check(f"a loop with period = {label}", at is not None, True,
          "a decoder stuck on a longer unit is still stuck")

print("\n-- the boundary between the two ----------------------------------")
# JSON where the varying part is tiny: the hardest legitimate case, because it
# is closest in shape to a loop while still being correct output.
tight = "".join('{"id":%d,"status":"established","conflict":null,"authored_by":"model"},'
                % i for i in range(300))
at, _ = feed(tight)
check("tightly packed objects differing only by an id", at, None,
      "correct output whose repeated part dominates. If this fails the guard "
      "is still too blunt for structured work")

# And the same thing WITHOUT the varying id — which is a loop.
looped = '{"id":7,"status":"established","conflict":null,"authored_by":"model"},' * 300
at, _ = feed(looped)
check("the same objects with the id NOT varying", at is not None, True,
      "identical units back to back and nothing between: that is a loop "
      "whatever it is made of")

print("\n-- the report says something useful ------------------------------")
at, w = feed(para * 30)
check("it records the period it found", w.period > 0, True,
      f"period={w.period} — 'the same 240 characters appeared 5 times' was all "
      f"anyone got, which is why a false positive could not be told from a "
      f"real one without the buffer")

print("\n-- and the evidence is kept so a stop can be checked -------------")
# THE OTHER HALF. When the guard tripped it discarded everything and reported a
# fragment, so a false positive could not be told from a real loop: the run was
# dead, the prompt was spent, and the only evidence was the last few hundred
# characters. With the file it is a ten second check.
import pathlib                                       # noqa: E402
from app.services.model_router import _dump_loop     # noqa: E402

at, w = feed(para * 30)
path = _dump_loop(w, "answer", "openrouter:z-ai/glm-5.3")
check("a dump is written", bool(path), True, "nothing to inspect afterwards")

body = pathlib.Path(path).read_text(encoding="utf-8") if path else ""
check("it records the period", "period:" in body)
check("it names no service to a firm's screen, only to this file",
      "glm-5.3" in body, True,
      "this file is for the supplier and lives beside the case data; the "
      "MODEL is exactly what you need to know when judging a stop")
check("it contains the actual text, not a summary",
      body.count(para.strip()[:60]) > 3, True,
      "a fragment is what caused the argument in the first place")

folder = pathlib.Path(path).parent
for i in range(30):
    _dump_loop(w, "answer", "m")
kept = list(folder.glob("*.txt"))
check("old dumps are pruned", len(kept) <= 20, True,
      f"{len(kept)} files — a guard that fills a host's disk is a worse fault "
      f"than the one it was written to catch")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
