#!/usr/bin/env python3
"""An answer cut off keeps every whole entry and invents none.  python tests/partial_json_test.py"""
import json
import sys

import _paths  # noqa: F401
from app.services.partial_json import salvage

full = {"summary": {"headline": "h, {x} \"q\""}, "findings": [
    {"finding_id": f"f{i}", "title": f"t{i} ]}}", "asks": [{"ask": "a?", "options": ["x", "y"]}]} for i in range(5)],
    "confirmations": [{"confirmation_id": "c1"}]}
text = json.dumps(full)
bad = 0
for n in range(1, len(text)):
    got = salvage(text[:n])
    if got is None:
        continue
    for key, val in got.items():
        if key == "findings":
            bad += any(f != full["findings"][i] for i, f in enumerate(val))
        elif key == "confirmations":
            bad += any(c != full["confirmations"][i] for i, c in enumerate(val))
        else:
            bad += val != full[key]
at = text.index('"f3"')
kept = salvage(text[:at + 3])
ok = not bad and [f["finding_id"] for f in kept["findings"]] == ["f0", "f1", "f2"] and salvage("sorry") is None
print("ok" if ok else f"FAIL bad={bad} {kept}")
sys.exit(0 if ok else 1)
