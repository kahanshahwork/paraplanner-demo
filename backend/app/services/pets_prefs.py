"""
The pet settings: one small file in the data folder, for this PC.

    {"enabled": true, "size": "medium", "hide_names": false}

PER PC, NOT PER PERSON. The pets are drawn on the screen of the PC the app is
installed on, so their settings belong to that PC. The file is in the data folder
(beside settings.json) so an app update never touches it.

A MISSING OR DAMAGED FILE MEANS THE DEFAULTS, never an error: pets are a comfort,
and a broken file must not stop anything else.
"""
from __future__ import annotations

import logging
from pathlib import Path

from app.core import settings as _settings
from app.storage import disk

log = logging.getLogger("paraplanner.pets")

SIZES = ("small", "medium", "large")
DEFAULTS = {"enabled": True, "size": "medium", "hide_names": False}


def _path() -> Path:
    return Path(_settings.DATA_ROOT) / "pets.json"


def load() -> dict:
    out = dict(DEFAULTS)
    try:
        raw = disk.read_json(_path(), {}) or {}
        if isinstance(raw, dict):
            if isinstance(raw.get("enabled"), bool):
                out["enabled"] = raw["enabled"]
            if raw.get("size") in SIZES:
                out["size"] = raw["size"]
            if isinstance(raw.get("hide_names"), bool):
                out["hide_names"] = raw["hide_names"]
    except Exception:                                          # noqa: BLE001
        log.warning("pets.json could not be read; using the defaults", exc_info=True)
    return out


def save(patch: dict) -> dict:
    """Apply only the keys that are valid; ignore the rest. Returns what is now set."""
    cur = load()
    if isinstance(patch.get("enabled"), bool):
        cur["enabled"] = patch["enabled"]
    if patch.get("size") in SIZES:
        cur["size"] = patch["size"]
    if isinstance(patch.get("hide_names"), bool):
        cur["hide_names"] = patch["hide_names"]
    disk.write_json(_path(), cur)
    return cur
