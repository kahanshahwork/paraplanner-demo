"""
Does the money add up.

Two checks, both arithmetic, neither knowing anything about advice:

  pots     each pot of money is followed through its movements in order. Taking more than it
           holds is a finding. A pot whose amount is not stated cannot be checked, and is said so.
  totals   a table row headed Total is compared with the rows above it.

Who lists the movements is the model; who adds them up is this file.
"""
from __future__ import annotations

import re
from typing import Optional

_TOLERANCE = 2.0


def _amount(v) -> Optional[float]:
    if isinstance(v, bool) or v in (None, ""):
        return None
    try:
        n = float(str(v).replace(",", "").replace("$", "").strip())
    except ValueError:
        return None
    return n if n >= 0 else None


def _key(name: str) -> str:
    return re.sub(r"\W+", " ", str(name or "")).strip().lower()


def _money(v: float) -> str:
    return f"${v:,.0f}" if abs(v - round(v)) < 0.005 else f"${v:,.2f}"


def pots(money: dict) -> list[dict]:
    """[{pot, title, what}] for each pot that does not add up or cannot be checked."""
    money = money if isinstance(money, dict) else {}
    named = {}
    for p in money.get("pots") or []:
        if isinstance(p, dict) and _key(p.get("name")):
            named[_key(p["name"])] = {"name": str(p["name"]).strip(), "opening": _amount(p.get("amount")),
                                      "held": _amount(p.get("amount")), "taken": [], "short": 0.0}
    for m in money.get("movements") or []:
        if not isinstance(m, dict):
            continue
        amount = _amount(m.get("amount"))
        if amount is None:
            continue
        src, dst = named.get(_key(m.get("from"))), named.get(_key(m.get("to")))
        if src is dst:
            continue
        if src is not None:
            what = str(m.get("what") or f"to {m.get('to')}").strip()
            when = str(m.get("when") or "").strip()
            src["taken"].append(f"{_money(amount)} {what}" + (f" ({when})" if when else ""))
            if src["held"] is not None:
                src["held"] -= amount
                src["short"] = max(src["short"], -src["held"])
        if dst is not None:
            dst["held"] = (dst["held"] or 0.0) + amount
    out = []
    for key, p in named.items():
        if p["short"] > _TOLERANCE:
            start = f" It starts with {_money(p['opening'])}." if p["opening"] is not None else ""
            out.append({"pot": key, "title": f"{p['name']} is used for more than it holds",
                        "level": "must",
                        "what": f"{p['name']} is short by {_money(p['short'])}.{start} Taken from it: "
                                + "; ".join(p["taken"]) + "."})
        elif p["held"] is None and p["taken"]:
            out.append({"pot": key, "title": f"The amount in {p['name']} is not stated", "level": "good",
                        "what": f"So it cannot be checked that there is enough for: " + "; ".join(p["taken"]) + "."})
    return out


# ------------------------------------------------------------------- totals ---
_CELL_MONEY = re.compile(r"^\**\s*(-|−)?\s*\$\s*([\d,]+(?:\.\d+)?)\s*(?:p\.?a\.?|per year|a year)?\s*\**$", re.I)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def _figure(cell: str) -> Optional[float]:
    m = _CELL_MONEY.match(cell or "")
    if not m:
        return None
    n = float(m.group(2).replace(",", ""))
    return -n if m.group(1) else n


def totals(document: str) -> list[dict]:
    """A table's Total row against the rows above it. Only a column that is money in every
    row is added, and a table with a part-total in it is left alone."""
    out, table, heading = [], [], ""

    def check():
        rows = [_cells(x) for x in table if not re.fullmatch(r"[|\s:\-]+", x)]
        if len(rows) < 4:                         # a heading, at least two rows and the total
            return
        body, last = rows[1:-1], rows[-1]
        label = lambda r: r[0].strip("* ").lower()                       # noqa: E731
        if not label(last).startswith("total") or any("total" in label(r) for r in body):
            return
        for col in range(1, len(last)):
            said = _figure(last[col])
            parts = [_figure(r[col]) if col < len(r) else None for r in body]
            if said is None or any(p is None for p in parts):
                continue
            added = sum(parts)
            if abs(added - said) > max(_TOLERANCE, len(parts) * 0.5):
                name = rows[0][col].strip("* ") if col < len(rows[0]) else ""
                out.append({"pot": f"total {heading} {col}", "heading": heading, "level": "must",
                            "title": f"A total under {heading or 'the document'} does not add up",
                            "what": f"The {name + ' ' if name else ''}total says {_money(said)}; "
                                    f"the rows above add to {_money(added)}."})

    for line in (document or "").splitlines():
        if line.strip().startswith("|"):
            table.append(line.strip())
            continue
        check()
        table = []
        h = re.match(r"^#{1,4}\s+(.*)$", line.strip())
        if h:
            heading = h.group(1).strip()
    check()
    return out
