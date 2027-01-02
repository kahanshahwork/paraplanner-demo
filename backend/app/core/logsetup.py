"""
A log that survives a restart.

WHY THIS EXISTS
The launcher's log is opened for writing each time the app starts, on purpose,
so it only ever says what happened THIS run. That is right for "why will it not
start" and useless for "it went wrong on Tuesday and somebody restarted it on
Wednesday" — by the time anyone asks, the evidence has been overwritten.

This adds a second, rotating log in the data folder (outside the install, so an
upgrade does not delete it): five files of about a megabyte. It is read by the
support bundle that is sent ONLY when someone asks for one from the admin panel,
and by nothing else.

It never raises. A read-only folder or a full disk must not stop the app.
"""
from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

LOG_NAME = "paraiq.log"
_installed = False


def log_dir() -> Path:
    from app.core.settings import DATA_ROOT
    return DATA_ROOT / "_logs"


def log_path() -> Path:
    from app.storage import vault
    return vault.LOG_FILE if vault.enabled() else log_dir() / LOG_NAME


class _Handler(logging.handlers.RotatingFileHandler):
    """The same log, kept locked once a passphrase is set. A locked file can't be added to line
    by line, so the recent lines are held in memory and the whole file is written again. Lines
    logged while ParaIQ is locked wait in memory."""

    KEEP = 300_000                                     # characters

    def __init__(self, *args, **kwargs):
        super().__init__(*args, delay=True, **kwargs)
        self._text: str | None = None
        self._waiting: list[str] = []

    def _locked_log(self):
        from app.storage import vault
        return vault.LOG_FILE

    def let_go(self):
        """Close the readable log file, so it can be replaced by the locked one (Windows
        refuses to replace a file that is open)."""
        self.acquire()
        try:
            if self.stream is not None:
                self.stream.close()
                self.stream = None
        finally:
            self.release()

    def emit(self, record):
        from app.storage import vault
        if not vault.enabled():
            return super().emit(record)
        try:
            self.let_go()
            line = self.format(record) + "\n"
            if vault.locked():
                self._text = None
                self._waiting = (self._waiting + [line])[-200:]
                return
            path = self._locked_log()
            if self._text is None:
                self._text = vault.read_plain(path).decode("utf-8", "replace") if path.exists() else ""
            self._text = (self._text + "".join(self._waiting) + line)[-self.KEEP:]
            self._waiting = []
            vault.write_sealed(path, self._text.encode("utf-8"))
        except Exception:                              # noqa: BLE001
            self.handleError(record)


def install() -> bool:
    """Attach the rotating file handler once. Returns whether it is active."""
    global _installed
    if _installed:
        return True
    try:
        from app.storage import vault
        folder = log_dir()
        if not vault.enabled():
            folder.mkdir(parents=True, exist_ok=True)
        handler = _Handler(folder / LOG_NAME, maxBytes=1_000_000, backupCount=4, encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handler.setLevel(logging.INFO)
        root = logging.getLogger()
        if root.level in (logging.NOTSET, logging.WARNING):
            root.setLevel(logging.INFO)
        root.addHandler(handler)
        # These log every request URL at INFO. Useful nowhere, noisy everywhere.
        for noisy in ("httpx", "httpcore", "watchfiles", "multipart"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
        _installed = True
        return True
    except Exception:                                          # noqa: BLE001
        return False


def tail(max_lines: int = 400, max_bytes: int = 120_000) -> str:
    """The last lines of the current log, newest last. Empty if unreadable."""
    try:
        p = log_path()
        if not p.is_file():
            return ""
        with open(p, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read().decode("utf-8", "replace")
        lines = data.splitlines()
        return "\n".join(lines[-max_lines:])
    except Exception:                                          # noqa: BLE001
        return ""
