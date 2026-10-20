"""Named control planes: where publish_kits.py and promote.py may send things.

The supplier runs TWO Workers: "live" (the one clients use) and "demo" (an
exact, separate copy for trying things first). Both tools need to be told which
one they are talking to, and the dangerous mistake is the obvious one - pointing
a demo change at the live Worker.

So a target is a NAME, and the addresses and secrets live in one file that is
NOT in the repo:

    %USERPROFILE%\\ParaIQ-targets.json

    {
      "demo": {"url": "https://paraiq-demo.yourname.workers.dev", "secret": "..."},
      "live": {"url": "https://paraplanner-kits.yourname.workers.dev", "secret": "..."}
    }

(Set PARAIQ_TARGETS to keep the file somewhere else.)

A target called "live" is PROTECTED unless the file says otherwise: anything that
writes to it makes you type the word LIVE first. That is a speed bump, not a
lock - it exists so a command cannot reach clients while you are thinking about
the demo.

Standard library only.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional


class TargetError(Exception):
    """Something the person can fix, said in words they can act on."""


def targets_path() -> Path:
    raw = os.environ.get("PARAIQ_TARGETS", "").strip().strip('"')
    return Path(raw).expanduser() if raw else Path.home() / "ParaIQ-targets.json"


class Target:
    def __init__(self, name: str, url: str, secret: str, protected: bool):
        self.name, self.url, self.secret, self.protected = name, url, secret, protected

    def __repr__(self) -> str:                       # never print the secret
        return f"Target({self.name!r}, {self.url!r}, protected={self.protected})"


def _clean_url(url: str) -> str:
    return str(url or "").strip().rstrip("/")


def _valid_url(url: str) -> bool:
    # https for anything real. Plain http is allowed for the machine itself only,
    # which is what the tests use; an admin secret must never cross the internet
    # unencrypted.
    return (url.startswith("https://")
            or url.startswith("http://127.0.0.1")
            or url.startswith("http://localhost"))


def load_targets(path: Optional[Path] = None) -> dict[str, Target]:
    path = path or targets_path()
    if not path.is_file():
        raise TargetError(
            f"No targets file at {path}.\n"
            f"Create it with your two Workers - see DEMO-ENVIRONMENT.md, step "
            f"'Tell your tools about both Workers'.")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:                        # noqa: BLE001
        raise TargetError(f"{path} is not valid JSON ({exc}).") from exc
    if not isinstance(data, dict) or not data:
        raise TargetError(f"{path} must be an object with at least one target.")

    out: dict[str, Target] = {}
    for name, cfg in data.items():
        if not isinstance(cfg, dict):
            raise TargetError(f"Target '{name}' in {path} must be an object.")
        url, secret = _clean_url(cfg.get("url")), str(cfg.get("secret") or "").strip()
        if not url or not secret:
            raise TargetError(f"Target '{name}' in {path} needs both a url and a secret.")
        if not _valid_url(url):
            raise TargetError(f"Target '{name}': the url must start with https://")
        protected = cfg.get("protected")
        protected = (str(name).lower() == "live") if protected is None else bool(protected)
        out[str(name)] = Target(str(name), url, secret, protected)

    urls = {}
    for t in out.values():
        if t.url in urls:
            raise TargetError(
                f"Targets '{urls[t.url]}' and '{t.name}' have the same url. They "
                f"must be two different Workers - that is the whole point.")
        urls[t.url] = t.name
    return out


def get_target(name: str, path: Optional[Path] = None) -> Target:
    ts = load_targets(path)
    if name not in ts:
        raise TargetError(f"No target named '{name}'. Known: {', '.join(sorted(ts))}.")
    return ts[name]


def confirm_protected(target: Target, what: str, assume_yes: bool = False,
                      ask: Callable[[str], str] = input) -> bool:
    """Make the person type the target's name before writing to a protected one."""
    if not target.protected:
        return True
    if assume_yes:
        return True
    word = target.name.upper()
    answer = ask(f"\n{what}\nThis changes the '{target.name}' Worker, which clients use.\n"
                 f"Type {word} to continue, anything else to stop: ")
    return answer.strip() == word


def admin_call(target: Target, method: str, path: str, body: Optional[dict] = None,
               timeout: float = 60.0) -> Any:
    """One call to a Worker's /admin surface, returning parsed JSON."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        target.url + path, data=data, method=method,
        headers={
            "Content-Type": "application/json",
            "X-Admin-Secret": target.secret,
            # Cloudflare's edge rejects urllib's default agent with error 1010
            # before the Worker sees the request, and the 403 looks exactly like
            # a wrong secret. Naming the tool gets it through.
            "User-Agent": "paraiq-promote/1.0",
            "Accept": "application/json",
        })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        if e.code == 403 and ("1010" in detail or "error code" in detail):
            raise TargetError(
                f"'{target.name}': blocked by Cloudflare's edge (error 1010), not by "
                f"your Worker. Turn off Browser Integrity Check for this route.") from e
        if e.code == 403:
            raise TargetError(
                f"'{target.name}': the Worker rejected the admin secret. Check the "
                f"secret in ParaIQ-targets.json matches that Worker's ADMIN_SECRET.") from e
        if e.code == 404:
            raise TargetError(
                f"'{target.name}': this Worker has no {path}. Its worker.js is older "
                f"than this tool - paste the current worker.js into it.") from e
        raise TargetError(f"'{target.name}' answered {e.code} for {path}: {detail}") from e
    except urllib.error.URLError as e:
        raise TargetError(f"'{target.name}': could not reach {target.url} ({e.reason}).") from e
