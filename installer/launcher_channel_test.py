#!/usr/bin/env python3
"""The launcher takes its port, lock name, log folder and window title from the channel.

    python launcher_channel_test.py

WHY. launcher.pyw runs under pythonw (no console), so a wrong value shows up as a
shortcut that does nothing. Live must behave exactly as it always did (port 8000,
the original single-instance lock, the original log folder); the demo must use its
own, or starting one app refuses to start the other. A damaged channel.json must
produce a message box and a clean exit, not silence.

Windows-only calls (ctypes.windll) are stubbed so this runs anywhere.
"""
from __future__ import annotations

import ctypes
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "backend"))
from app import channel                                      # noqa: E402

PASS, FAIL = [], []


def check(name, got, want=True):
    ok = got == want
    (PASS if ok else FAIL).append(name)
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        print(f"         got  {got!r}\n         want {want!r}")


boxes: list[str] = []


class _Win:
    class user32:
        @staticmethod
        def MessageBoxW(_h, body, _title, _flags):
            boxes.append(str(body))
            return 1

    class kernel32:
        pass


ctypes.windll = _Win          # type: ignore[attr-defined]


def load(channel_file: Path):
    os.environ["PP_CHANNEL_FILE"] = str(channel_file)
    for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[m]
    loader = importlib.machinery.SourceFileLoader("launcher_under_test", str(HERE / "launcher.pyw"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("launcher_under_test", loader))
    try:
        loader.exec_module(mod)
        return mod
    except SystemExit as exc:
        return exc.code


with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    (t / "live.json").write_text(json.dumps(channel.LIVE_DEFAULTS), encoding="utf-8")
    (t / "demo.json").write_text(json.dumps(channel.DEMO_DEFAULTS), encoding="utf-8")
    (t / "bad.json").write_text("{broken", encoding="utf-8")

    print("\n-- live behaves exactly as before ---------------------------------")
    m = load(t / "live.json")
    check("port 8000", m.PORT, 8000)
    check("title ParaIQ", m.TITLE, "ParaIQ")
    check("log folder is still Paraplanner", m.LOG_DIR.name, "Paraplanner")
    check("single-instance lock is the original", m.CHANNEL.mutex, "ParaplannerSingleInstance")

    print("\n-- demo uses its own of each --------------------------------------")
    d = load(t / "demo.json")
    check("port 8001", d.PORT, 8001)
    check("title says DEMO", d.TITLE, "ParaIQ DEMO")
    check("own log folder", d.LOG_DIR.name, "ParaIQ-Demo")
    check("own single-instance lock", d.CHANNEL.mutex, "ParaIQDemoSingleInstance")
    check("no value shared with live", (d.PORT, d.LOG_DIR.name, d.CHANNEL.mutex) != (m.PORT, m.LOG_DIR.name, m.CHANNEL.mutex))

    print("\n-- a damaged channel.json is a message, not silence ---------------")
    boxes.clear()
    code = load(t / "bad.json")
    check("exits with an error", code, 1)
    check("and says why in a message box", len(boxes) == 1 and "live app or the demo app" in boxes[0])

    print("\n-- the browser is opened on an address a cache cannot answer -------")
    import tempfile as _tf
    fake_app = Path(_tf.mkdtemp())
    (fake_app / "frontend" / "dist").mkdir(parents=True)
    (fake_app / "frontend" / "dist" / "build.json").write_text(
        json.dumps({"ui_build": "0.7.14+2610191200"}), encoding="utf-8")
    m.HERE = fake_app
    u = m.open_url()
    check("it carries the screen build", u, "http://localhost:8000/?ui=0.7.14%2B2610191200")
    (fake_app / "frontend" / "dist" / "build.json").unlink()
    u = m.open_url()
    check("with no build file it still carries a changing token",
          u.startswith("http://localhost:8000/?ui=") and len(u) > len("http://localhost:8000/?ui="))
    d.HERE = fake_app
    check("the demo opens its own port", d.open_url().startswith("http://localhost:8001/?ui="), True)
    src = (HERE / "launcher.pyw").read_text(encoding="utf-8-sig")
    check("the previous run's log is kept, not overwritten", "launcher.prev.log" in src, True)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
