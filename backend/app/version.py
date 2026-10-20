"""The app version. One number, one place.

WHY THIS FILE EXISTS
The version used to be written down twice: once here in the Python, once in
installer/paraplanner.iss. Nothing kept them in step, so they drifted â€” the
installer built 0.6.0 while every install reported itself to the control plane
as 0.4.0. The admin panel showed a version that had not been true for months,
which made "which version is that firm on?" unanswerable at exactly the moment
it mattered: diagnosing a firm's problem remotely.

Both numbers still exist, because Inno Setup cannot import Python. What is new
is version_test.py, which reads both and fails when they disagree. The build
cannot produce an installer that lies about itself.

CHANGING THE VERSION
Change it here AND in installer/paraplanner.iss. Run version_test.py. It will
tell you if you missed one.
"""
from __future__ import annotations

APP_VERSION = "0.7.17"
