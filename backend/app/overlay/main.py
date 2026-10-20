"""
The desktop overlay: a small separate program that shows one pet per running job
on top of everything else on this PC's screen.

WHY A SEPARATE PROGRAM. A web page cannot draw outside its browser window, and
the pets have to stay in view when the browser is hidden or another program is in
front. So the tray program starts this beside the app. If it crashes the app does
not notice; if the app stops, it exits; if the person turns pets off, it is
stopped. Nothing it does can touch a case or a document: it can only ask the app
one question ("what is running?") over this PC's loopback and draw the answer.

WHAT IT KNOWS. For each running job: the case's name, what is running, how long,
and how it ended. Nothing else. The question goes to this PC only (127.0.0.1) and
carries a random key made when the app started.

THE SHAPE OF THIS FILE. `Overlay` is the logic (what to show, when to draw, what
a click means) and takes everything it needs from the outside: a feed, a platform
(windows, screens, clicks) and a clock. On Windows the platform is winwin.py; in
the tests it is a fake, so every decision here is tested without a screen.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable, Optional

from app.overlay import model, render

log = logging.getLogger("paraiq.overlay")

POLL_SECONDS = 1.0
GIVE_UP_AFTER = 60.0           # no answer from the app for this long: it has gone, so go too
PARENT_CHECK_SECONDS = 5.0
FPS_BUSY = 8.0                 # working, or just ended (hop, shake, glow)
FPS_CALM = 2.0                 # an ended pet standing still
CALM_AFTER = 5.0               # seconds after an ending before it stands still
REASSERT_TOP_SECONDS = 2.0     # keep ourselves above windows that also claim the top


class FeedError(Exception):
    pass


def http_feed(port: int, token: str, timeout: float = 2.0) -> Callable[[], dict]:
    """The one question the overlay asks, and the one thing it may change (switching
    itself off from the right-click menu)."""
    base = f"http://127.0.0.1:{int(port)}/api/pets"

    def get() -> dict:
        req = urllib.request.Request(base + "/feed", headers={"X-Overlay-Token": token})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as exc:                               # noqa: BLE001
            raise FeedError(f"{type(exc).__name__}: {exc}") from exc

    def off() -> None:
        req = urllib.request.Request(base + "/feed/off", data=b"{}", method="POST",
                                     headers={"X-Overlay-Token": token, "Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=timeout).read()
        except Exception:                                      # noqa: BLE001
            log.warning("could not switch pets off", exc_info=True)

    def click(page: str) -> Optional[bool]:
        req = urllib.request.Request(base + "/click", data=json.dumps({"page": page}).encode("utf-8"),
                                     method="POST",
                                     headers={"X-Overlay-Token": token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return bool(json.loads(r.read().decode("utf-8")).get("live"))
        except Exception:                                      # noqa: BLE001
            log.warning("could not tell the app about a click", exc_info=True)
            return None

    get.off = off                                              # type: ignore[attr-defined]
    get.click = click                                          # type: ignore[attr-defined]
    return get


class Overlay:
    def __init__(self, feed: Callable[[], dict], platform, *, port: int = 0, positions: Optional[Path] = None,
                 parent_pid: Optional[int] = None, open_page: Optional[Callable[[str], None]] = None,
                 off: Optional[Callable[[], None]] = None):
        self.feed, self.plat = feed, platform
        self.port = port
        self.parent_pid = parent_pid
        self.open_page = open_page or (lambda page: webbrowser.open(f"http://localhost:{port}{page}"))
        self.off = off or getattr(feed, "off", lambda: None)
        self.tell_click = getattr(feed, "click", lambda page: None)
        self.positions_path = positions
        self.book = model.PetBook()
        self.saved = model.load_positions(positions)
        self.windows: dict[str, object] = {}
        self.rects: dict[str, tuple] = {}
        self.next_draw: dict[str, float] = {}
        self.renderers: dict[float, render.PetRenderer] = {}
        self.enabled = True
        self.size_name = "medium"
        self.next_poll = 0.0
        self.last_ok: Optional[float] = None
        self.next_parent_check = 0.0
        self.next_top = 0.0
        self.shown = True
        self.scale = 0.0
        self.running = True

    # ---- helpers
    def _scale(self) -> float:
        return render.SIZES.get(self.size_name, 0.8) * max(1.0, float(self.plat.dpi_scale()))

    def _renderer(self, scale: float) -> render.PetRenderer:
        key = round(scale, 3)
        if key not in self.renderers:
            if len(self.renderers) > 3:
                self.renderers.clear()
            self.renderers[key] = render.PetRenderer(scale)
        return self.renderers[key]

    def _destroy(self, pid: str) -> None:
        w = self.windows.pop(pid, None)
        self.rects.pop(pid, None)
        self.next_draw.pop(pid, None)
        if w is not None:
            try:
                w.destroy()
            except Exception:                                  # noqa: BLE001
                log.warning("could not close a pet window", exc_info=True)

    def _destroy_all(self) -> None:
        for pid in list(self.windows):
            self._destroy(pid)

    def _go_to(self, page: str) -> None:
        """Bring the open app window forward and let its page move to the right place.
        A new tab is opened only when no page of the app is open."""
        live = None
        try:
            live = self.tell_click(page)
        except Exception:                                      # noqa: BLE001
            log.warning("click report failed", exc_info=True)
        try:
            if getattr(self.plat, "raise_app_window", lambda match: False)(model.is_app_window):
                return
        except Exception:                                      # noqa: BLE001
            log.warning("could not bring the app window forward", exc_info=True)
        if live is not True:
            self.open_page(page)

    # ---- what the person does to a pet
    def _handle(self, ev: tuple, now: float) -> None:
        kind, pid = ev[0], ev[1]
        pv = self.book.pets.get(pid)
        if kind == "click" and pv and pv.page:
            self._go_to(pv.page)
        elif kind == "moved" and pv:
            _, _, x, y = ev
            self.saved[pv.key] = [int(x), int(y)]
            if pid in self.rects:
                r = self.rects[pid]
                self.rects[pid] = (int(x), int(y), int(x) + (r[2] - r[0]), int(y) + (r[3] - r[1]))
            model.save_positions(self.positions_path, self.saved)
        elif kind == "dismiss":
            self.book.dismiss(pid)
        elif kind == "off":
            self.off()
            self.enabled = False

    # ---- one turn of the loop
    def step(self, now: float) -> bool:
        """Do what is due. Returns False when the overlay should end."""
        self.plat.pump()
        for ev in self.plat.drain_events():
            self._handle(ev, now)

        if self.parent_pid and now >= self.next_parent_check:
            self.next_parent_check = now + PARENT_CHECK_SECONDS
            if not self.plat.process_alive(self.parent_pid):
                log.info("the app has gone; closing the overlay")
                return False

        if now >= self.next_poll:
            self.next_poll = now + (POLL_SECONDS if self.enabled else 2 * POLL_SECONDS)
            try:
                data = self.feed()
                self.last_ok = now
                self.enabled = bool(data.get("enabled", True))
                self.size_name = data.get("size", "medium")
                self.book.update(data.get("pets", []), now)
            except FeedError as exc:
                if self.last_ok is None:
                    self.last_ok = now                         # start counting from the first miss
                if now - self.last_ok > GIVE_UP_AFTER:
                    log.info("the app does not answer (%s); closing the overlay", exc)
                    return False

        suppressed = False
        try:
            suppressed = bool(self.plat.suppressed())
        except Exception:                                      # noqa: BLE001
            pass
        if not self.enabled or suppressed:
            # Off, or a presentation / full-screen program is up: hide, keep the windows.
            if self.shown:
                for w in self.windows.values():
                    w.show(False)
                self.shown = False
            return True

        visible = self.book.visible(now)
        ids = {p.id for p in visible}
        for pid in [p for p in self.windows if p not in ids]:
            self._destroy(pid)

        scale = self._scale()
        rend = self._renderer(scale)
        if self.scale and abs(scale - self.scale) > 1e-6:      # the size setting or the screen DPI changed
            self._destroy_all()
        self.scale = scale
        w, h = rend.size
        placer = model.Placer(self.plat.work_areas(), w, h, self.saved)

        for pv in visible:
            if pv.id not in self.windows:
                taken = [r for i, r in self.rects.items() if i != pv.id]
                x, y = placer.place(pv.key, taken)
                try:
                    self.windows[pv.id] = self.plat.create(pv.id, w, h, x, y)
                except Exception:                              # noqa: BLE001
                    log.exception("could not create a pet window")
                    continue
                self.rects[pv.id] = (x, y, x + w, y + h)
                self.next_draw[pv.id] = 0.0
            win = self.windows[pv.id]
            if not self.shown:
                win.show(True)
            if now >= self.next_draw.get(pv.id, 0.0):
                busy = pv.state == "working" or pv.since(now) < CALM_AFTER
                self.next_draw[pv.id] = now + 1.0 / (FPS_BUSY if busy else FPS_CALM)
                try:
                    win.set_image(rend.frame(pv.name, pv.state, pv.task, pv.seconds(now), pv.t(now), pv.since(now)))
                except Exception:                              # noqa: BLE001
                    log.exception("could not draw a pet")
        self.shown = True

        if now >= self.next_top:
            self.next_top = now + REASSERT_TOP_SECONDS
            for win in self.windows.values():
                try:
                    win.raise_to_top()
                except Exception:                              # noqa: BLE001
                    pass
        return True

    def close(self) -> None:
        self._destroy_all()


def _log_setup() -> None:
    try:
        from app import channel
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / channel.current().log_dir
        base.mkdir(parents=True, exist_ok=True)
        f = base / "overlay.log"
        if f.is_file() and f.stat().st_size > 200_000:
            f.write_text("", encoding="utf-8")
        logging.basicConfig(filename=str(f), level=logging.INFO, encoding="utf-8",
                            format="%(asctime)s %(levelname)s %(message)s")
    except Exception:                                          # noqa: BLE001
        logging.basicConfig(level=logging.INFO)


def positions_file() -> Optional[Path]:
    try:
        from app import channel
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / channel.current().log_dir / "overlay-positions.json"
    except Exception:                                          # noqa: BLE001
        return None


def main(argv: list[str]) -> int:
    _log_setup()
    port, parent = 0, None
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            port = int(argv[i + 1])
        if a == "--parent" and i + 1 < len(argv):
            parent = int(argv[i + 1])
    token = os.environ.get("PARAIQ_OVERLAY_TOKEN", "")
    if not (port and token):
        log.error("started without a port or key; nothing to do")
        return 2
    if os.name != "nt":
        log.error("the desktop overlay is only available on Windows")
        return 3
    try:
        from app.overlay import winwin
        plat = winwin.WinPlatform()
    except Exception:                                          # noqa: BLE001
        log.exception("the overlay could not start its windows")
        return 4
    ov = Overlay(http_feed(port, token), plat, port=port, positions=positions_file(), parent_pid=parent)
    log.info("overlay started (port %s, parent %s)", port, parent)
    try:
        while ov.step(time.monotonic()):
            time.sleep(0.03)
    except KeyboardInterrupt:
        pass
    except Exception:                                          # noqa: BLE001
        log.exception("the overlay stopped on an error")
        return 5
    finally:
        ov.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
