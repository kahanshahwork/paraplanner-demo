"""
check_ccm names the parameters whose shape breaks the output spec's own rules.

    python tests/output_check_test.py

WHAT BROKE. A run read a fillable-form fact find whose values it could not
place into table rows. It emitted one parameter typed AUD whose "value" was a
pasted block of `IV2: 10000; 1_14: 10000; …` with status "unknown". The screen
formatted it as dollars and printed "$NaN" — a figure-shaped nothing — and the
spec's own rule (value MUST be null when status is unknown) was broken without
anything saying so.

WHAT THIS GUARDS
  * IT NAMES, IT NEVER FIXES. The picture passed in must come out untouched:
    "correcting" a value would be the guessing the kit forbids, and silently
    dropping the text would hide what the model actually said.
  * THE REAL FAILURE IS CAUGHT — a numeric-unit parameter holding text, and a
    blank-status parameter holding a value, each on its own and both at once.
  * IT DOES NOT CRY WOLF. Numbers written the ways a form writes them
    ("$10,000", "10,000", "7.5%"), a real written 0, a boolean, a date and
    plain text on a non-numeric unit are all fine. A check that flags good
    rows teaches people to ignore the one that matters.
  * A MALFORMED PICTURE IS NOT ITS JOB. Wrong shapes return nothing rather than
    raising: the JSON parser owns that failure, and this runs on every result.
"""
import copy
import tempfile
import os

_TMP = tempfile.mkdtemp(prefix="pp-outcheck-test-")
os.environ["PP_DATA_ROOT"] = _TMP
import _paths  # noqa: F401,E402

from app.services.extraction import check_ccm  # noqa: E402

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


def ccm(*params, label="Assets and liabilities"):
    return {"areas": [{"area_id": "a_assets", "label": label, "parameters": list(params)}]}


def P(pid, value, unit="AUD", status="established", label=None):
    return {"param_id": pid, "label": label or pid, "value": value, "unit": unit, "status": status}


# --------------------------------------------------------------------------- #
print("\nthe reported failure is caught")
# --------------------------------------------------------------------------- #
blob = "IV2: 10000; 1_14: 10000; MVINSIV2: 50000"
got = check_ccm(ccm(P("p_form", blob, "AUD", "unknown", "Lifestyle asset form values")))
check("exactly one entry", len(got), 1)
e = got[0] if got else {}
check("it names the parameter", (e.get("param_id"), e.get("label")),
      ("p_form", "Lifestyle asset form values"))
check("it names the area", e.get("area"), "Assets and liabilities")
check("both rules fire on it", sorted(e.get("problems", [])),
      ["non_numeric_value", "value_with_blank_status"])
check("the detail is one readable sentence",
      "status is 'unknown'" in e.get("detail", "") and "not a number" in e.get("detail", ""), True,
      note=e.get("detail"))

check("a number on a not_held row is flagged",
      [x["problems"] for x in check_ccm(ccm(P("a", 5000, "AUD", "not_held")))],
      [["value_with_blank_status"]])
check("text on an AUD row that is established is flagged",
      [x["problems"] for x in check_ccm(ccm(P("a", "see schedule", "AUD", "established")))],
      [["non_numeric_value"]])
check("text on a percent row is flagged",
      [x["problems"] for x in check_ccm(ccm(P("a", "high", "percent")))],
      [["non_numeric_value"]])
check("conflicted with a value is flagged (the spec says null)",
      len(check_ccm(ccm(P("a", 1, "AUD", "conflicted")))), 1)

# --------------------------------------------------------------------------- #
print("\ngood rows are left alone")
# --------------------------------------------------------------------------- #
fine = ccm(
    P("n1", 10000), P("n2", "10000"), P("n3", "$10,000"), P("n4", "10,000"),
    P("n5", 0), P("n6", 12.5, "percent"), P("n7", "7.5%", "percent"),
    P("n8", 5, "years"), P("b", True, "boolean"), P("d", "2026-07-01", "date"),
    P("t", "Kim", None), P("h", None, "AUD", "not_held"),
    P("u", None, "AUD", "unknown"), P("c", None, "AUD", "conflicted"),
    P("nd", None, "AUD", "not_disclosed"), P("dv", "2030-01-01", "date", "derived"),
)
check("a clean picture yields no entries", check_ccm(fine), [])

# --------------------------------------------------------------------------- #
print("\nit names, it never fixes")
# --------------------------------------------------------------------------- #
bad = ccm(P("p_form", blob, "AUD", "unknown"), P("ok", 10000))
snapshot = copy.deepcopy(bad)
check_ccm(bad)
check("the picture passed in is byte-for-byte unchanged", bad, snapshot)

# --------------------------------------------------------------------------- #
print("\na wrong shape returns nothing instead of raising")
# --------------------------------------------------------------------------- #
for label, thing in [("None", None), ("a list", []), ("a string", "x"), ("no areas", {}),
                     ("areas not a list of dicts", {"areas": ["x", 3]}),
                     ("parameters not dicts", {"areas": [{"parameters": ["x", None, 4]}]}),
                     ("areas is None", {"areas": None})]:
    try:
        r = check_ccm(thing)
    except Exception as exc:                                    # noqa: BLE001
        r = f"RAISED {exc!r}"
    check(f"{label}", r, [])

big = ccm(*[P(f"p{i}", "text", "AUD") for i in range(500)])
check("the list is capped, not unbounded", len(check_ccm(big)), 200)

print(f"\n{PASS} passed, {FAIL} failed")
import sys
sys.exit(1 if FAIL else 0)
