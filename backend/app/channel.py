"""
Which ParaIQ this is: the live app clients get, or the demo app the supplier tries
changes in first.

WHY THIS EXISTS
The supplier keeps TWO copies of the whole app. Every change lands in the demo
copy first, is tried against the demo control plane, and only then is carried to
the live copy that clients are given. For that to be safe the two must be able to
sit on one PC without touching each other, and neither may be able to use the
other's licence. Everything that has to differ between them is in ONE small file,
backend/channel.json, and read here. Nothing else in the code branches on it.

WHAT DIFFERS, AND WHY EACH ONE IS A REAL COLLISION
  data_dir      the folder under ProgramData that holds settings, accounts, cases.
                Shared, the demo would open a client's cases (and write test data
                into them).
  port          two servers cannot listen on one port, and a browser tab pointing
                at the wrong one looks identical.
  install_dir   the program folder.
  app_id        Inno Setup's identity for the installation. Shared, installing the
                demo would UPGRADE the live install in place.
  mutex         the "already running" lock. Shared, starting one app refuses to
                start the other.
  log_dir       the launcher log.
  firewall_rule the rule name (and so its removal on uninstall).
  cookie        the sign-in cookie. Browsers key cookies by host, not port, so
                localhost:8000 and localhost:8001 SHARE them: signing in to the
                demo would silently sign the live app out. A separate name fixes it.

THE LIVE VALUES ARE THE ORIGINAL HARD-CODED ONES, unchanged. An installed client
app must keep finding its data in ...\\Paraplanner\\data and keep its AppId, or
an update would strand every firm's records. A missing channel.json therefore
means "live", exactly as before this file existed.

THE KEY GUARD
A licence is issued by one control plane. The control plane says which channel it
belongs to in every reply (`channel`; absent means live), and an app of the other
channel refuses the reply BEFORE saving anything. So a live key typed into the demo
app, or a demo key typed into a live client's app, is a clear message instead of a
quietly mixed-up installation.

No imports from the rest of the app: settings.py reads this to find the data
folder, so importing settings here would be a loop.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_FILE = BACKEND / "channel.json"

# Names are rendered into the Inno script and into PowerShell, so they are held to
# a boring alphabet. A quote or backslash in a name would break the installer
# compile or, worse, compile into something else.
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}$")
_TOKEN = re.compile(r"^[A-Za-z0-9_]{1,40}$")
_GUID = re.compile(r"^\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}$")
_SLUG = re.compile(r"^[a-z][a-z0-9-]{0,15}$")

FIELDS = ("channel", "label", "app_name", "port", "data_dir", "install_dir",
          "app_id", "mutex", "log_dir", "firewall_rule", "installer_prefix",
          "removal_pubkey")

# The values every client install has always used. Also what a missing file means.
LIVE_DEFAULTS = {
    "channel": "live",
    "label": "",
    "app_name": "ParaIQ",
    "port": 8000,
    "data_dir": "Paraplanner",
    "install_dir": "ParaIQ",
    "app_id": "{8A7C4E12-3B5D-4F91-9C2A-1D6E8F0B7A34}",
    "mutex": "ParaplannerSingleInstance",
    "log_dir": "Paraplanner",
    "firewall_rule": "ParaIQ",
    "installer_prefix": "ParaIQSetup",
    # The admin panel's Ed25519 public key (64 hex characters), pasted in by hand
    # from Settings once the owner wants remote removal available on this channel.
    # Blank means the feature is off: nothing this app receives can be trusted, so
    # it is never even asked for. (Section 12 of the global context.)
    "removal_pubkey": "",
}

# What the demo copy is seeded with. The AppId is fixed here, once, so every demo
# installer is the same product to Windows and upgrades cleanly over the last one.
DEMO_DEFAULTS = {
    "channel": "demo",
    "label": "DEMO",
    "app_name": "ParaIQ DEMO",
    "port": 8001,
    "data_dir": "ParaIQ-Demo",
    "install_dir": "ParaIQ-Demo",
    "app_id": "{9F6F2C8A-D50C-4149-A48E-9676343D5ACF}",
    "mutex": "ParaIQDemoSingleInstance",
    "log_dir": "ParaIQ-Demo",
    "firewall_rule": "ParaIQ Demo",
    "installer_prefix": "ParaIQSetup-demo",
    "removal_pubkey": "",
}

# Fields that must differ between two channels for them to coexist on one PC.
ISOLATION_FIELDS = ("port", "data_dir", "install_dir", "app_id", "mutex",
                    "log_dir", "firewall_rule", "installer_prefix")


class ChannelError(ValueError):
    """channel.json exists but cannot be trusted. Said in words to act on."""


@dataclass(frozen=True)
class Channel:
    channel: str
    label: str
    app_name: str
    port: int
    data_dir: str
    install_dir: str
    app_id: str
    mutex: str
    log_dir: str
    firewall_rule: str
    installer_prefix: str
    removal_pubkey: str

    @property
    def is_live(self) -> bool:
        return self.channel == "live"

    @property
    def cookie_name(self) -> str:
        # Live keeps the original name, so a client's existing sign-in survives
        # the update that introduced this file.
        return "pp_session" if self.is_live else f"pp_session_{self.channel.replace('-', '_')}"

    def as_dict(self) -> dict:
        return {f: getattr(self, f) for f in FIELDS}


def validate(raw: dict) -> Channel:
    """Check a channel description. Raises ChannelError naming the field."""
    if not isinstance(raw, dict):
        raise ChannelError("channel.json must be a JSON object.")
    missing = [f for f in FIELDS if f not in raw]
    if missing:
        raise ChannelError("channel.json is missing: " + ", ".join(missing) + ".")
    extra = [k for k in raw if k not in FIELDS]
    if extra:
        raise ChannelError("channel.json has unknown field(s): " + ", ".join(sorted(extra)) + ".")

    def bad(field, why):
        raise ChannelError(f"channel.json: '{field}' {why} (got {raw.get(field)!r}).")

    if not isinstance(raw["channel"], str) or not _SLUG.match(raw["channel"]):
        bad("channel", "must be a short lowercase name such as live or demo")
    if not isinstance(raw["label"], str) or len(raw["label"]) > 16 or not re.match(r"^[A-Za-z0-9 ]*$", raw["label"]):
        bad("label", "must be up to 16 letters, digits or spaces (blank for live)")
    if raw["channel"] != "live" and not raw["label"].strip():
        bad("label", "must say what this is (e.g. DEMO) for any channel that is not live")
    for f in ("app_name", "data_dir", "install_dir", "log_dir", "firewall_rule", "installer_prefix"):
        if not isinstance(raw[f], str) or not _NAME.match(raw[f]):
            bad(f, "may use only letters, digits, space, dot, dash and underscore")
    if not isinstance(raw["mutex"], str) or not _TOKEN.match(raw["mutex"]):
        bad("mutex", "may use only letters, digits and underscore")
    if not isinstance(raw["app_id"], str) or not _GUID.match(raw["app_id"]):
        bad("app_id", "must be a GUID in braces, like {8A7C4E12-3B5D-4F91-9C2A-1D6E8F0B7A34}")
    if not isinstance(raw["removal_pubkey"], str) or not (
            raw["removal_pubkey"] == "" or re.match(r"^[0-9a-fA-F]{64}$", raw["removal_pubkey"])):
        bad("removal_pubkey", "must be blank, or exactly 64 hex characters (an Ed25519 public key)")
    port = raw["port"]
    if isinstance(port, bool) or not isinstance(port, int) or not (1024 <= port <= 65535):
        bad("port", "must be a whole number from 1024 to 65535")
    return Channel(**{f: raw[f] for f in FIELDS})


def load(path: Optional[Path] = None) -> Channel:
    """Read channel.json. A missing file means live, as it always has.

    A file that is PRESENT but wrong raises: guessing "live" for a demo build
    whose file is damaged would point it at a client's data folder.
    """
    path = Path(path) if path else Path(os.environ.get("PP_CHANNEL_FILE") or DEFAULT_FILE)
    if not path.is_file():
        return validate(dict(LIVE_DEFAULTS))
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:                          # noqa: BLE001
        raise ChannelError(f"{path} is not valid JSON ({exc}).") from exc
    return validate(raw)


_current: Optional[Channel] = None


def current() -> Channel:
    global _current
    if _current is None:
        _current = load()
    return _current


def reset_for_tests() -> None:
    global _current
    _current = None


def default_data_root(windows: bool, programdata: str = "", home: Optional[Path] = None) -> Path:
    """Where this channel's data lives when nothing overrides it."""
    c = current()
    if windows:
        return Path(programdata or r"C:\ProgramData") / c.data_dir / "data"
    # "Paraplanner" -> ~/.paraplanner (unchanged); "ParaIQ-Demo" -> ~/.paraiq-demo
    return (home or Path.home()) / ("." + c.data_dir.lower().replace(" ", "-")) / "data"


# --------------------------------------------------------------------------- #
# The key guard
# --------------------------------------------------------------------------- #

def reply_channel(reply) -> str:
    """The channel a control-plane reply says it belongs to. Absent means live."""
    value = reply.get("channel") if isinstance(reply, dict) else None
    value = str(value or "").strip().lower()
    return value or "live"


def reply_mismatch(reply) -> Optional[str]:
    """None when the reply is from this app's own channel, else a sentence for a person.

    Never raises, and says which way round it is, because "wrong licence" alone
    sends someone off to re-copy a key that was copied perfectly.
    """
    mine, theirs = current(), reply_channel(reply)
    if theirs == mine.channel:
        return None
    if mine.is_live:
        return (f"That licence belongs to the {theirs.upper()} service, not to the live "
                f"service this app reports to. Use a live licence key here, or install "
                f"the {theirs.upper()} app to use that one.")
    if theirs == "live":
        return (f"That is a live licence key, and this is the {mine.label or mine.channel.upper()} app. "
                f"Use a {mine.label or mine.channel.upper()} licence key here. "
                f"(If this IS a {mine.label or mine.channel.upper()} key, its Worker is answering as live: "
                f"set its CHANNEL variable to {mine.channel} and deploy.)")
    return (f"That licence belongs to the {theirs.upper()} service; this app is "
            f"{mine.label or mine.channel.upper()}.")
