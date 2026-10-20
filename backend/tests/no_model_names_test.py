#!/usr/bin/env python3
"""No firm-facing screen may name a model, a provider or the router.

    python tests/no_model_names_test.py

THE RULE. The assistant is called Orin. A firm buys an outcome, not a router.
Naming the model tells them which service is behind the product, roughly what it
costs to run, and that they could buy it directly — none of which is theirs to
know.

WHY THIS IS A TEST AND NOT A COMMENT. The rule was already written down, in
prose, in four separate files: the usage page dropped an entire "by model" tab
over it, the chat header says "Orin, and nothing else", and the pickers were
deliberately removed from Extraction and Review. And the extraction RESULT panel
still rendered {result.model_id} in bold — openrouter:openai/gpt-5.6-luna-pro,
on the screen a paraplanner looks at after every single upload. Four comments
did not stop a fifth surface leaking it, because a comment only reaches whoever
opens that file.

SCOPE. Firm-facing screens only. The admin app is the supplier's own tool and
names models everywhere, correctly. Inside this repo, variables and API fields
may say "model" — the rule is about what is RENDERED.

TO PROVE THIS CATCHES THE BUG, put {result.model_id} back into the extraction
result panel in Extraction.jsx.
"""
from __future__ import annotations

import pathlib
import re
import sys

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


here = pathlib.Path(__file__).resolve().parent
src = here.parent.parent / "frontend" / "src"   # tests/ -> backend/ -> repo

print("\n-- the frontend is where it is expected --------------------------")
check("frontend/src found", src.is_dir(), True, str(src))
if FAIL:
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1)

# Everything a JSX file renders: {...} inside markup, and quoted strings that
# reach the page. Comments are stripped first — the files EXPLAIN the rule at
# length and quoting the rule is not breaking it.
COMMENT = re.compile(r"/\*.*?\*/|(?<!:)//[^\n]*", re.S)

# SENT IS NOT SHOWN. Both are {...} in a JSX file: `api.createChat({model_id})`
# passes an id to the server, `<strong>{result.model_id}</strong>` puts it on a
# firm's screen. Only the second is a leak, and a check that cannot tell them
# apart gets switched off within a week.
#
# So: an interpolation that is a CHILD of an element — preceded by `>` — or the
# value of an attribute a person can read. Everything else is code.
IDENT = (r"model_id|modelId|model_name|upstream_model|provider_name"
         r"|served_by|generation_id")
RENDERS_ID = re.compile(
    r"(?:>\s*|(?:title|placeholder|aria-label|alt)\s*=\s*)"
    r"\{[^{}]*\b(?:" + IDENT + r")\b[^{}]*\}")

# A literal that names a service, however it is spelled.
NAMES_A_SERVICE = re.compile(
    r"openrouter:|z-ai/|openai/gpt|anthropic/|claude-|glm-\d|coreweave|decart"
    r"|fireworks|deepinfra|novita|baseten|together\.ai", re.I)

print("\n-- no firm-facing screen renders a model or provider id ----------")
offenders = []
services = []
for f in sorted(src.rglob("*.jsx")):
    text = COMMENT.sub("", f.read_text(encoding="utf-8", errors="replace"))
    rel = f.relative_to(src).as_posix()
    for m in RENDERS_ID.finditer(text):
        line = text[:m.start()].count("\n") + 1
        offenders.append(f"{rel}:{line}  {m.group(0)[:70]}")
    for m in NAMES_A_SERVICE.finditer(text):
        line = text[:m.start()].count("\n") + 1
        services.append(f"{rel}:{line}  …{m.group(0)}…")

check("nothing renders a model or provider identifier", offenders, [],
      "the extraction result panel printed the full router id in bold, on the "
      "screen shown after every upload:\n         "
      + "\n         ".join(offenders))

check("no service is named in any rendered string", services, [],
      "\n         ".join(services))

print("\n-- and Orin is what the screens actually say ---------------------")
chat = (src / "features" / "chat" / "Chat.jsx").read_text(encoding="utf-8")
check("the chat still says Orin", "Orin" in chat)

ext = (src / "features" / "cases" / "Extraction.jsx").read_text(encoding="utf-8")
check("so does the extraction result", "Orin" in ext, True,
      "the card has a slot where the model name used to be; leaving it blank "
      "invites the next person to fill it back in")

usage = (src / "features" / "usage" / "Usage.jsx").read_text(encoding="utf-8")
check("the usage page still has no by-model tab",
      not re.search(r'id:\s*"model"', usage), True,
      "that tab printed the router id in a monospace font")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
