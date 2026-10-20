#!/usr/bin/env python3
"""A brand-new Worker database must be enough for worker.js.

    python schema_test.py

WHAT THIS GUARDS. A second Worker (the demo) is built from scratch: new KV, new
D1, run the schema file, paste worker.js. If schema-full.sql is missing a table
or column that worker.js queries, the new Worker serves licences and then fails
the first time an install reports usage - the exact failure the schema-full.sql
header describes happening once already.

So this runs EVERY SQL statement in worker.js against an empty in-memory SQLite
database built only from schema-full.sql. SQLite checks the tables and columns
when it prepares a statement, so a missing one fails here, on your PC, before it
fails on Cloudflare.

It also checks the setup guides point at the right schema file.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PASS, FAIL = [], []


def check(name, got, want=True, detail=""):
    ok = got == want
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name + (f"  - {detail}" if not ok and detail else ""))
    if not ok and not detail:
        print(f"         got  {got!r}\n         want {want!r}")


src = (HERE / "worker.js").read_text(encoding="utf-8")
schema = (HERE / "schema-full.sql").read_text(encoding="utf-8")

db = sqlite3.connect(":memory:")
db.executescript(schema)
tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

stmts = []
for m in re.finditer(r"prepare\(\s*(`(?:[^`\\]|\\.)*`|\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')", src):
    body = m.group(1)[1:-1]
    if re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE|WITH)\b", body, re.I):
        stmts.append(body)

check("worker.js has SQL to check", len(stmts) > 30, True, f"found {len(stmts)}")

bad = []
for body in stmts:
    # ${...} is a JavaScript interpolation (an IN list or a fragment). It is
    # replaced with something harmless; what is being checked is every table and
    # column NAME, which the interpolations never contain.
    body = re.sub(r"IN\s*\(\s*\$\{[^}]*\}\s*\)", "IN ('')", body)
    body = re.sub(r"\$\{[^}]*\}", " ", body)
    nums = [int(n) for n in re.findall(r"\?(\d+)", body)]
    n = max(nums) if nums else len(re.findall(r"\?", body))
    try:
        db.execute("EXPLAIN " + body, [""] * n)
    except Exception as exc:                       # noqa: BLE001
        flat = re.sub(r"\s+", " ", body)[:120]
        bad.append(f"{exc} | {flat}")
check("every statement in worker.js is valid against schema-full.sql", bad, [])

used = set(re.findall(r"\b(?:FROM|INTO|UPDATE|JOIN)\s+([a-z_]+)", " ".join(stmts), re.I))
used = {t for t in used if t.lower() not in ("select", "set")}
check("every table worker.js uses is created by schema-full.sql",
      sorted(t for t in used if t.lower() not in tables), [])

# The dashboard console is where a new database is created, and the file made
# for it is comment-free - a twin of schema-full.sql. Two copies of
# one schema drift; this is what stops it.
def shape(sql):
    d = sqlite3.connect(":memory:")
    d.executescript(sql)
    tabs = {n: [tuple(r[1:6]) for r in d.execute(f"PRAGMA table_info({n})")]
            for (n,) in d.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")}
    idx = sorted(n for (n,) in d.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"))
    return tabs, idx


clean = (HERE / "schema-console-clean.sql").read_text(encoding="utf-8")
check("schema-console-clean.sql has no comments (it is the version made for the dashboard console)", "--" not in clean)
check("and builds exactly the same tables, columns and indexes as schema-full.sql",
      shape(clean) == shape(schema))

for fname in ("SETUP.md", "DEMO-ENVIRONMENT.md"):
    path = HERE / fname
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        check(f"{fname} tells you to paste schema-console-clean.sql into the console",
              "schema-console-clean.sql" in text)
        check(f"{fname} does not send a new database to the incomplete schema.sql",
              not re.search(r"paste the whole of\s+`schema\.sql`", text))

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
