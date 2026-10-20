"""
Keeps the desktop overlay running exactly when it should be, from the tray program.

  pets switched on  and the overlay not running  ->  start it
  pets switched off and the overlay running      ->  stop it
  the overlay died while pets are on             ->  start it again, a few times

THE LIMIT ON RESTARTS. If the overlay keeps dying (a driver, a security product, a
bug nobody has seen yet) restarting it for ever would be a loop that burns the
person's PC for the sake of a decoration. After five starts inside ten minutes it
stops trying and says so in the log; switching pets off and on again tries afresh.

This module decides; starting a process is `spawn()`, passed in, so the decisions
are tested without Windows (overlay_test.py).
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("paraiq.overlay")

MAX_STARTS = 5
WINDOW_SECONDS = 600.0
RETRY_AFTER = 5.0
POLL_SECONDS = 3.0


class Supervisor:
    def __init__(self, enabled: Callable[[], bool], spawn: Callable[[], object], *,
                 clock: Callable[[], float] = time.monotonic):
        self.enabled, self.spawn, self.clock = enabled, spawn, clock
        self.child = None
        self.starts: list[float] = []
        self.gave_up = False
        self.was_wanted = False
        self.not_before = 0.0
        self._stop = threading.Event()

    def _alive(self) -> bool:
        return self.child is not None and self.child.poll() is None

    def tick(self) -> None:
        now = self.clock()
        try:
            want = bool(self.enabled())
        except Exception:                                      # noqa: BLE001
            want = False
        if want and not self.was_wanted:                       # switched on (again): a fresh start
            self.gave_up, self.starts = False, []
        self.was_wanted = want

        if not want:
            if self._alive():
                self._end()
            self.child = None
            return
        if self._alive() or self.gave_up or now < self.not_before:
            return
        self.starts = [t for t in self.starts if now - t < WINDOW_SECONDS]
        if len(self.starts) >= MAX_STARTS:
            self.gave_up = True
            log.warning("the desktop pets keep stopping; not starting them again until they are "
                        "switched off and on")
            return
        self.starts.append(now)
        self.not_before = now + RETRY_AFTER
        try:
            self.child = self.spawn()
        except Exception:                                      # noqa: BLE001
            log.exception("could not start the desktop pets")
            self.child = None

    def _end(self) -> None:
        try:
            self.child.terminate()
            try:
                self.child.wait(timeout=3)
            except Exception:                                  # noqa: BLE001
                self.child.kill()
        except Exception:                                      # noqa: BLE001
            log.warning("could not stop the desktop pets cleanly", exc_info=True)

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:                                  # noqa: BLE001
                log.exception("pet supervisor error")
            self._stop.wait(POLL_SECONDS)

    def start_thread(self) -> threading.Thread:
        t = threading.Thread(target=self.run, name="pets", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self._stop.set()
        if self._alive():
            self._end()
        self.child = None


def pythonw() -> str:
    """The windowless interpreter beside the one running us (the bundled one)."""
    exe = Path(sys.executable)
    cand = exe.with_name("pythonw.exe")
    return str(cand if cand.is_file() else exe)


def spawn_real(port: int, backend_dir: Path) -> Callable[[], object]:
    """A function that starts the overlay and returns the process."""
    def spawn():
        folder = backend_dir / "app" / "overlay"
        script = folder / "run.pyc" if (folder / "run.pyc").is_file() else folder / "run.py"
        cmd = [pythonw(), str(script),
               "--port", str(port), "--parent", str(os.getpid())]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.Popen(cmd, cwd=str(backend_dir), creationflags=flags, close_fds=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return spawn
