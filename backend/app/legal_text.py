"""
The wording of the copyright notice, and the copy of the terms built into the app.

KEPT FREE OF ANY IMPORT FROM THE APP so the installer's build script can read it
(to put the notice on the setup screen) without starting the app's storage or
touching a data folder. services/legal.py builds on this.

TO CHANGE WHO THE NOTICE NAMES, change COPYRIGHT_HOLDER below. The sign-in bar,
the terms screen, Settings, the sidebar and the installer all read it from here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

# ---- change these lines to change who the notice names -------------------------
PRODUCT = "ParaIQ"
COPYRIGHT_HOLDER = "Kahan Shah and Meet Patel"
FIRST_YEAR = 2026
# ---------------------------------------------------------------------------------

BUNDLED_VERSION = "bundled-2"
BUNDLED_FILE = Path(__file__).resolve().parent / "legal" / "terms.md"

def copyright_line() -> str:
    year = datetime.now(timezone.utc).year
    span = str(FIRST_YEAR) if year <= FIRST_YEAR else f"{FIRST_YEAR}–{year}"
    return f"© {span} {COPYRIGHT_HOLDER}. All rights reserved."


NOTICE_HEADLINE = f"{PRODUCT} is proprietary, copyrighted software."

# The short notice shown before anybody signs in, on the terms screen, in Settings
# and on the installer's first page. The long text (who owns it, the licence, what
# is prohibited, the penalties, privacy) is the policy in legal/terms.md.
NOTICE_BODY = (
    f"{PRODUCT} and all of its parts are protected by copyright under the Copyright "
    "Act, 1957 and other laws. No part of it — including its code, screens, text, "
    "design, prompts, instruction sets, file formats, data structures and "
    "documentation — may be copied, replicated, extracted, dissected, decompiled, "
    "disassembled, reverse engineered, modified, rebranded, resold, sublicensed or "
    "used to build another product or service, in whole or in part. Trying to break, "
    "bypass or tamper with any protection in it, or helping anyone else to do so, is "
    "strictly prohibited. Infringement is a civil wrong and a criminal offence "
    "(Copyright Act, 1957, sections 63, 63B, 65A and 65B), punishable by "
    "imprisonment of up to three years and a fine of up to \u20b92,00,000, and may "
    "lead to an injunction, damages, withdrawal of your licence and removal of this "
    "installation from your computer."
)


# One line for the bar along the bottom of the sign-in screens, where space is short.
NOTICE_SHORT = (
    f"No part of {PRODUCT} may be copied, dissected, reverse engineered, rebranded or "
    "reproduced, and its protections must not be broken or bypassed. Infringement is a "
    "criminal offence under the Copyright Act, 1957."
)


def notice() -> dict:
    return {"copyright": copyright_line(), "headline": NOTICE_HEADLINE,
            "body": NOTICE_BODY, "short": NOTICE_SHORT, "product": PRODUCT}


def notice_text() -> str:
    """The same notice as plain text, for the installer's licence page."""
    return f"{NOTICE_HEADLINE}\n{copyright_line()}\n\n{NOTICE_BODY}"




_FALLBACK_TEXT = ("ParaIQ Copyright and Privacy Policy\n\nParaIQ is proprietary, copyrighted software. "
                  "You may use it only as your licence allows. You must not copy, "
                  "dissect, reverse engineer, rebrand or resell any part of it.")


def bundled_terms_raw() -> str:
    """The copy of the terms that ships inside the app (title on the first line)."""
    try:
        return BUNDLED_FILE.read_text(encoding="utf-8")
    except Exception:                                          # noqa: BLE001
        return _FALLBACK_TEXT


def terms_plain(raw: str | None = None) -> str:
    """The policy as plain text, for the installer's licence page.

    The policy is written in a small markup (## headings, **bold**, - bullets,
    numbered lines, | tables |) that the app draws properly. The setup screen shows
    plain text, so the markup is removed here and a table becomes labelled lines.
    """
    import re
    raw = bundled_terms_raw() if raw is None else raw
    title, _, body = raw.strip().partition("\n")
    out = [title.strip().upper(), "=" * max(8, len(title.strip())), ""]
    header = None
    for line in body.splitlines():
        t = line.rstrip()
        if t.startswith("|"):
            cells = [c.strip() for c in t.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                continue
            if header is None:
                header = cells
                continue
            out.append("  " + cells[0])
            for h, c in zip(header[1:], cells[1:]):
                out.append(f"      {h}: {c}")
            out.append("")
            continue
        header = None
        if t.startswith("## "):
            out += ["", t[3:].strip().upper(), "-" * len(t[3:].strip()), ""]
            continue
        if t.startswith("- "):
            t = "  \u2022 " + t[2:]
        t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
        t = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"\1", t)
        out.append(t)
    text = "\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
