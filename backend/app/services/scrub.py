"""Blank the parts of a message that identify a client before it leaves this PC.

Error text is sent whole so the supplier sees what the user saw. Paths, file names,
email addresses, secrets, the program's own client and case ids, and long personal
numbers (tax file, national insurance, policy and account numbers) are replaced;
other numbers and the model service's ids are kept because the supplier needs them.
"""
from __future__ import annotations

import re

_EXT = (r"pdf|docx?|xlsx?|xlsm|csv|pptx?|txt|rtf|odt|ods|msg|eml|png|jpe?g|gif|tiff?|"
        r"bmp|heic|zip|ccm")

_WIN_PATH_EXT = re.compile(r"[A-Za-z]:[\\/][^\r\n\"'<>|?*]*?\.(?:%s)\b" % _EXT, re.I)
_UNC_PATH = re.compile(r"\\\\[^\s\\]+\\[^\s\"'<>|?*]*")
_WIN_PATH = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|?*]*")
_POSIX_PATH = re.compile(r"(?<![\w.:])/(?:[\w.\-~ ]+/)+[\w.\-~ ]*")
_FILE_NAME = re.compile(r"[^\s\\/\"'<>|?*:]+(?: [^\s\\/\"'<>|?*:]+){0,6}\.(?:%s)\b" % _EXT, re.I)
_EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
_URL_QUERY = re.compile(r"(https?://[^\s?#]+)[?#][^\s\"')]*")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._\-+/=]{8,}")
_KEYISH = re.compile(r"\b(?:sk|pk)-[A-Za-z0-9_\-]{12,}")
_APP_ID = re.compile(r"\b(?:cli|cas|case|team|usr|user|chat|run|rev|doc)_[0-9a-f]{6,}\b", re.I)
_NI = re.compile(r"\b[A-Z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D]\b")
_TFN = re.compile(r"\b\d{3}[ -]\d{3}[ -]\d{3}\b")
_LONG_NUM = re.compile(r"(?<!gen-)\b\d{8,}\b")
_WS = re.compile(r"[ \t]+")

ERROR_MAX = 600


def scrub(text, max_len: int = ERROR_MAX) -> str:
    if text is None:
        return ""
    s = str(text)
    s = _BEARER.sub(r"\1 <secret>", s)
    s = _KEYISH.sub("<secret>", s)
    s = _WIN_PATH_EXT.sub("<path>", s)
    s = _UNC_PATH.sub("<path>", s)
    s = _WIN_PATH.sub("<path>", s)
    s = _URL_QUERY.sub(r"\1", s)
    s = _POSIX_PATH.sub("<path>", s)
    s = _EMAIL.sub("<email>", s)
    s = _FILE_NAME.sub("<file>", s)
    s = _APP_ID.sub("<id>", s)
    s = _NI.sub("<number>", s)
    s = _TFN.sub("<number>", s)
    s = _LONG_NUM.sub("<number>", s)
    s = _WS.sub(" ", s).strip()
    if len(s) > max_len:
        s = s[: max(0, max_len - 1)] + "…"
    return s


_ROUTE_ID = re.compile(r"^(?:[A-Za-z]{2,5}_[0-9a-f]{4,}|[0-9a-f]{8,}|\d+)$", re.I)


def route_label(path: str) -> str:
    parts = []
    for seg in str(path or "").split("/"):
        parts.append("{id}" if seg and _ROUTE_ID.match(seg) else seg)
    return "/".join(parts)[:120]
