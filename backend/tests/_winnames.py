"""Make a Linux test run refuse file names the way Windows refuses them.

    import _winnames; _winnames.install()

WHY THIS EXISTS. The app is written and tested on Linux and runs on Windows. Linux
accepts almost any name in a file path; Windows will not accept  " < > | ? *  or a
control character, and answers with OSError (WinError 123). A route that was handed
such a name looked for a file on Linux, found nothing and said "not found" -- and on
Windows the same call crashed with a 500. No Linux check could ever show it, so the
failure only appeared on the owner's PC, one route at a time (0.7.22, four rounds).

install() wraps the file calls the app uses so that, on any system other than
Windows, a path with such a character in any part raises the same kind of error
Windows raises. A test run with it on therefore fails on Linux exactly where Windows
would. On Windows it does nothing (the real thing is already there).

What it copies from Windows:
  * stat / lstat / scandir / listdir on such a name raise OSError(EINVAL) with
    winerror 123. pathlib's exists() and is_file() swallow exactly that error, as
    they do on Windows, so they answer False.
  * open / unlink / remove / mkdir / rmdir / rename / replace raise it too, and
    unlink(missing_ok=True) does NOT swallow it (it only swallows "file not found").
Only the characters are checked, not reserved device names or path length: those are
covered by safe_segment's own tests.
"""
from __future__ import annotations

import builtins
import errno
import io
import os
import re
import sys

_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')
_installed = False


class WinInvalidName(OSError):
    """What Windows raises for a name it cannot hold (WinError 123)."""
    winerror = 123


def _bad(path) -> bool:
    try:
        s = os.fspath(path)
    except TypeError:                      # a file descriptor, None ...
        return False
    if isinstance(s, bytes):
        s = s.decode("utf-8", "replace")
    parts = s.replace("\\", "/").split("/")
    # A drive-style first part ("C:") is legal on Windows; this guard only ever sees
    # POSIX paths, where the first part of an absolute path is empty.
    return any(_BAD.search(p) for p in parts if p)


def _wrap(mod, name: str, positions=(0,)) -> None:
    orig = getattr(mod, name)

    def guarded(*args, **kwargs):
        for i in positions:
            if i < len(args) and _bad(args[i]):
                raise WinInvalidName(errno.EINVAL,
                                     "Invalid argument (simulated WinError 123)",
                                     os.fspath(args[i]))
        return orig(*args, **kwargs)

    guarded.__name__ = name
    guarded.__wrapped__ = orig
    setattr(mod, name, guarded)


def install() -> bool:
    """Turn the guard on. False (and nothing changed) on Windows or if already on."""
    global _installed
    if _installed or sys.platform == "win32":
        return False
    for n in ("stat", "lstat", "open", "unlink", "remove", "mkdir", "rmdir",
              "scandir", "listdir", "chmod", "utime"):
        _wrap(os, n)
    for n in ("rename", "replace"):
        _wrap(os, n, (0, 1))
    _wrap(builtins, "open")
    _wrap(io, "open")
    _installed = True
    return True
