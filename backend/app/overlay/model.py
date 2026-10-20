"""
The overlay's decisions, apart from the windows that show them.

Given what the server says is running (the feed), this decides WHICH pets are on
screen, HOW LONG a finished one stays, and WHERE each one sits. It touches no
window and no clock of its own (time is passed in), so all of it is tested on any
machine (overlay_test.py).

HOW LONG A PET STAYS
  working   as long as the run goes on
  done      30 seconds, then it goes (the work is finished; nothing more to say)
  stopped   60 seconds (the person pressed Stop, or closed the tab)
  failed    90 seconds (the one worth noticing)
  and a pet can be sent away at once with a right-click.

WHERE A PET SITS
  The first time, in the bottom-right corner of the main screen, each new one to
  the left of the last. After the person drags one, it comes back to that spot
  next time the same job runs for the same case. A spot that is no longer on any
  screen (a monitor unplugged) is forgotten rather than leaving a pet out of reach.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Iterable, Optional

log = logging.getLogger("paraiq.overlay")

LINGER = {"done": 30.0, "stopped": 60.0, "failed": 90.0}
MAX_VISIBLE = 8
GAP = 10
MARGIN = 16
STATES = ("working", "done", "failed", "stopped")


class PetView:
    """What the overlay knows about one pet."""

    def __init__(self, pid: str, now: float):
        self.id = pid
        self.name = ""
        self.task = ""
        self.page = ""
        self.state = "working"
        self.born = now                 # the animation clock starts here
        self.state_since = now          # when it entered its current state
        self.started = now              # when the run began (for the timer)
        self.ended_at: Optional[float] = None
        self.key = ""

    def seconds(self, now: float) -> Optional[float]:
        return max(0.0, now - self.started) if self.state == "working" else None

    def t(self, now: float) -> float:
        return max(0.0, now - self.born)

    def since(self, now: float) -> float:
        return max(0.0, now - self.state_since)


class PetBook:
    def __init__(self):
        self.pets: dict[str, PetView] = {}
        self.order: list[str] = []
        self.dismissed: set[str] = set()

    def update(self, feed_pets: Iterable[dict], now: float) -> None:
        seen = []
        for raw in feed_pets or []:
            try:
                pid = str(raw["id"])
                state = raw.get("state") if raw.get("state") in STATES else "working"
            except Exception:                                  # noqa: BLE001
                continue
            seen.append(pid)
            pv = self.pets.get(pid)
            if pv is None:
                pv = PetView(pid, now)
                secs = raw.get("seconds")
                if isinstance(secs, (int, float)) and secs >= 0:
                    pv.started = now - float(secs)
                    pv.born = pv.started if secs < 3600 else now
                self.pets[pid] = pv
            pv.name = str(raw.get("name") or "")
            pv.task = str(raw.get("task") or "")
            pv.page = str(raw.get("page") or "")
            pv.key = f"{pv.page}|{pv.task}"
            if state != pv.state:
                pv.state = state
                pv.state_since = now
                pv.ended_at = None                             # its time starts again with the new ending
            if state != "working" and pv.ended_at is None:
                ago = raw.get("ended_ago")
                pv.ended_at = now - float(ago) if isinstance(ago, (int, float)) and ago >= 0 else now
                if pv.state_since > pv.ended_at:
                    pv.state_since = pv.ended_at
        # forget what the server has forgotten
        for pid in [p for p in self.pets if p not in seen]:
            self.pets.pop(pid, None)
            self.dismissed.discard(pid)
        self.order = seen

    def visible(self, now: float) -> list[PetView]:
        out = []
        for pid in self.order:
            pv = self.pets.get(pid)
            if pv is None or pid in self.dismissed:
                continue
            if pv.state != "working":
                limit = LINGER.get(pv.state, 30.0)
                if pv.ended_at is not None and now - pv.ended_at > limit:
                    continue
            out.append(pv)
        if len(out) > MAX_VISIBLE:                             # working ones win the places
            out = sorted(out, key=lambda p: (p.state != "working",))[:MAX_VISIBLE]
            out = [p for p in (self.pets[i] for i in self.order if i in {o.id for o in out})]
        return out

    def dismiss(self, pid: str) -> None:
        self.dismissed.add(pid)


# ------------------------------------------------------------- placement -----
Rect = tuple  # (left, top, right, bottom)


def overlap(a: Rect, b: Rect, slack: int = 6) -> bool:
    return not (a[2] - slack <= b[0] or b[2] - slack <= a[0] or a[3] - slack <= b[1] or b[3] - slack <= a[1])


def on_screen(rect: Rect, areas: list[Rect]) -> bool:
    """At least half of the pet, each way, is inside some screen's usable area."""
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    for l, t, r, b in areas:
        iw = min(rect[2], r) - max(rect[0], l)
        ih = min(rect[3], b) - max(rect[1], t)
        if iw >= w * 0.5 and ih >= h * 0.5:
            return True
    return False


def clamp_into(x: int, y: int, w: int, h: int, areas: list[Rect]) -> tuple[int, int]:
    """Nearest position that keeps the whole pet inside the area it is mostly in."""
    best = None
    for l, t, r, b in areas:
        cx = min(max(x, l), max(l, r - w))
        cy = min(max(y, t), max(t, b - h))
        d = (cx - x) ** 2 + (cy - y) ** 2
        if best is None or d < best[0]:
            best = (d, cx, cy)
    return (best[1], best[2]) if best else (x, y)


class Placer:
    def __init__(self, areas: list[Rect], w: int, h: int, saved: Optional[dict] = None):
        self.areas = areas or [(0, 0, 1280, 720)]
        self.w, self.h = w, h
        self.saved = dict(saved or {})

    def slot(self, i: int) -> tuple[int, int]:
        """The i-th default spot: bottom-right of the main screen, leftwards then upwards."""
        l, t, r, b = self.areas[0]
        per_row = max(1, (r - l - 2 * MARGIN + GAP) // (self.w + GAP))
        row, col = divmod(i, per_row)
        x = r - MARGIN - self.w - col * (self.w + GAP)
        y = b - MARGIN - self.h - row * (self.h + GAP)
        return max(l, x), max(t, y)

    def place(self, key: str, taken: list[Rect]) -> tuple[int, int]:
        s = self.saved.get(key)
        if isinstance(s, (list, tuple)) and len(s) == 2:
            rect = (int(s[0]), int(s[1]), int(s[0]) + self.w, int(s[1]) + self.h)
            if on_screen(rect, self.areas) and not any(overlap(rect, t) for t in taken):
                x, y = clamp_into(rect[0], rect[1], self.w, self.h, self.areas)
                return x, y
        for i in range(64):
            x, y = self.slot(i)
            rect = (x, y, x + self.w, y + self.h)
            if not any(overlap(rect, t) for t in taken):
                return x, y
        return self.slot(0)

    def remember(self, key: str, x: int, y: int) -> None:
        self.saved[key] = [int(x), int(y)]


# ------------------------------------------------------------ remembering -----
def load_positions(path: Optional[Path]) -> dict:
    try:
        if path and Path(path).is_file():
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): v for k, v in raw.items()
                        if isinstance(v, list) and len(v) == 2 and all(isinstance(n, int) for n in v)}
    except Exception:                                          # noqa: BLE001
        log.warning("overlay positions could not be read; starting fresh", exc_info=True)
    return {}


def save_positions(path: Optional[Path], saved: dict) -> None:
    try:
        if path:
            # Keep the file small: the most recent few jobs are all anyone returns to.
            items = list(saved.items())[-40:]
            Path(path).write_text(json.dumps(dict(items)), encoding="utf-8")
    except Exception:                                          # noqa: BLE001
        log.warning("overlay positions could not be saved", exc_info=True)


_BROWSERS = ("Google Chrome", "Microsoft Edge", "Mozilla Firefox", "Brave", "Opera", "Vivaldi", "Chromium")


def is_app_window(title: str) -> bool:
    """A browser window whose current tab is the app (its page title starts with the
    product name), or an app-mode window that carries only that name."""
    t = (title or "").strip()
    if not t.startswith("ParaIQ"):
        return False
    return t == "ParaIQ" or (t.split(" ")[0] == "ParaIQ" and any(b in t for b in _BROWSERS))
