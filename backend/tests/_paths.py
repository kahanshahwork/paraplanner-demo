"""Puts backend/ on sys.path so a test in this folder can `import app`.

Python puts the SCRIPT's folder first on sys.path. The tests used to sit in
backend/, so `import app` just worked. They live in backend/tests/ now, and
without this the first line that imports app fails with "No module named 'app'".

Every test imports this before anything from app:

    import _paths  # noqa: F401
"""
import pathlib
import sys

BACKEND = pathlib.Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# EVERY SUITE RUNS AS THE LIVE CHANNEL, WHICHEVER REPO IT IS IN. The code is the
# same in the live and demo copies and the same suites must pass in both; only
# backend/channel.json differs, and a suite that read it would pass in one repo
# and fail in the other. channel_test.py is the one suite that sets its own.
import os  # noqa: E402
os.environ.setdefault("PP_CHANNEL_FILE", str(pathlib.Path(__file__).resolve().parent / "channel.live.json"))
