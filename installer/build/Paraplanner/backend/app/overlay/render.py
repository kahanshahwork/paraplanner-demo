"""
Drawing one pet: Orin at a little monitor, with a case's name on the screen.

This is the SAME picture the Pets page draws in the browser (frontend/src/features/
pets/Pet.jsx and pet.css), redrawn with Pillow because a desktop window cannot
show a web page. Pillow is already part of ParaIQ (the tray icon uses it), so this
adds no library to any install.

PURE DRAWING. Nothing here touches Windows, the network or the disk beyond reading
the sprite files and looking for a font, so all of it can be tested - and looked
at - anywhere (overlay_test.py writes sheets of frames as PNG files).

UNITS. Everything is laid out in "base units" (the size the Pets page draws at:
the monitor is 216 wide) and multiplied by `scale`. The window code picks the
scale from the person's size setting and the screen's DPI.

HOW IT LOOKS ANIMATED. Nothing is stored: every frame is drawn fresh from the
clock `t` (seconds), so a frame is a pure function of (what the pet is, how long
it has been running, what time it is). That is what makes it testable, and it is
why a pet that is paused for a moment never gets out of step with itself.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Optional

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
SPRITES = HERE / "sprites"

# The canvas: the monitor is 216 x 206, with room above for Orin's hop and below
# for the monitor's shadow.
BASE_W, BASE_H = 232, 244
OX, OY = 8, 20                       # where the 216 x 206 pet sits in the canvas
SIZES = {"small": 0.6, "medium": 0.8, "large": 1.0}
SS = 2                               # drawn at twice the size, then shrunk: smooth edges

SCREEN = (12, 26, 30)
INK = (126, 232, 199)
INK_FAILED = (255, 154, 143)
INK_STOPPED = (241, 197, 110)
BLACK = (10, 10, 12)

LONG_NAME_GAP = 2.4                  # em of space between the two copies of a scrolling name
STATUS = {"working": "WORKING", "done": "DONE", "failed": "FAILED", "stopped": "STOPPED"}
LED = {"working": (47, 157, 107), "done": (47, 157, 107), "failed": (216, 88, 77), "stopped": (217, 164, 58)}
MOODS = {"working": ("attentive", "curious"), "done": ("excited",), "failed": ("confused",), "stopped": ("sleepy",)}


# ------------------------------------------------------------------ fonts -----
def _font_candidates(bold: bool) -> list[str]:
    win = os.environ.get("WINDIR", r"C:\Windows")
    f = os.path.join(win, "Fonts")
    out = ([os.path.join(f, "consolab.ttf"), os.path.join(f, "courbd.ttf"), os.path.join(f, "lucon.ttf")]
           if bold else [os.path.join(f, "consola.ttf"), os.path.join(f, "cour.ttf"), os.path.join(f, "lucon.ttf")])
    out += ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf" if bold
            else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/System/Library/Fonts/Menlo.ttc"]
    return out


_font_cache: dict = {}


def font(px: float, bold: bool = True):
    """A monospaced font at this pixel size. Falls back to Pillow's built-in font,
    so a PC with none of the usual fonts still gets a pet (plainer, not absent)."""
    key = (round(px * 4), bold)
    if key in _font_cache:
        return _font_cache[key]
    f = None
    for path in _font_candidates(bold):
        try:
            if os.path.isfile(path):
                f = ImageFont.truetype(path, max(6, int(round(px))))
                break
        except Exception:                                      # noqa: BLE001
            continue
    if f is None:
        try:
            f = ImageFont.load_default(size=max(6, int(round(px))))
        except Exception:                                      # noqa: BLE001
            f = ImageFont.load_default()
    _font_cache[key] = f
    return f


def text_width(f, s: str) -> float:
    try:
        return float(f.getlength(s))
    except Exception:                                          # noqa: BLE001
        return float(len(s) * 7)


# ---------------------------------------------------------- small helpers -----
def clean_name(name) -> str:
    s = " ".join(str(name if name is not None else "").split())
    return s or "Untitled case"


def elapsed(seconds) -> str:
    """75 -> '01:15'; 3725 -> '1:02:05'. Not a time -> ''."""
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds != seconds or seconds < 0:
        return ""
    s = int(seconds)
    h, m, r = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{r:02d}" if h else f"{m:02d}:{r:02d}"


def mood_for(state: str, t: float) -> str:
    moods = MOODS.get(state, MOODS["working"])
    return moods[int(max(0.0, t) / 3.5) % len(moods)]


def _ease(x: float) -> float:                                  # ease-in-out
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, x)))


def bob_offset(state: str, t: float, since: float) -> float:
    """Orin's vertical offset in base units (negative is up), as the page animates it."""
    if state == "done" and since < 2.6:                        # two hops, then still
        p = (since % 1.3) / 1.3
        return -16 * math.sin(math.pi * min(1, p / 0.3) / 2) if p < 0.3 else \
               -16 * (1 - _ease((p - 0.3) / 0.25)) if p < 0.55 else \
               -6 * math.sin(math.pi * (p - 0.55) / 0.15) if p < 0.70 else 0.0
    if state == "stopped":
        return -4 * math.sin(math.pi * ((t % 6.0) / 6.0)) ** 2
    return -4 * math.sin(math.pi * ((t % 2.6) / 2.6)) ** 2


def shake_offset(state: str, since: float) -> float:
    if state == "failed" and since < 1.2:
        return 4 * math.sin(2 * math.pi * since / 0.6)
    return 0.0


def paw_offset(state: str, t: float, which: int) -> float:
    if state != "working":
        return 0.0
    p = ((t + (0.25 if which else 0.0)) % 0.5) / 0.5
    return -5 * math.sin(math.pi * p) ** 2


def _lerp(a, b, k):
    return tuple(int(round(a[i] + (b[i] - a[i]) * k)) for i in range(len(a)))


# ---------------------------------------------------------------- renderer ----
class PetRenderer:
    """Draws frames at one scale. Build one per scale and reuse it: the monitor, the
    sprites and the fonts are drawn once and cached."""

    def __init__(self, scale: float = 0.8, sprite_dir: Optional[Path] = None):
        self.scale = float(scale)
        self.k = self.scale * SS                               # base unit -> working pixel
        self.sprite_dir = Path(sprite_dir) if sprite_dir else SPRITES
        self.size = (max(1, round(BASE_W * self.scale)), max(1, round(BASE_H * self.scale)))
        self._sprites: dict = {}
        self._body: Optional[Image.Image] = None
        self._screen_fx: Optional[Image.Image] = None

    # ---- coordinates
    def u(self, v: float) -> int:
        return int(round(v * self.k))

    def box(self, x0, y0, x1, y1):
        return (self.u(x0 + OX), self.u(y0 + OY), self.u(x1 + OX), self.u(y1 + OY))

    # ---- pieces drawn once
    def sprite(self, mood: str) -> Image.Image:
        if mood not in self._sprites:
            path = self.sprite_dir / f"orin-{mood}.png"
            if not path.is_file():
                path = self.sprite_dir / "orin-neutral.png"
            try:
                img = Image.open(path).convert("RGBA")
                self._sprites[mood] = img.resize((self.u(98), self.u(98)), Image.LANCZOS)
            except Exception:                                  # noqa: BLE001
                # No sprite on disk: a plain black blob is still Orin enough.
                img = Image.new("RGBA", (self.u(98), self.u(98)), (0, 0, 0, 0))
                ImageDraw.Draw(img).ellipse((self.u(8), self.u(10), self.u(90), self.u(90)), fill=BLACK + (255,))
                self._sprites[mood] = img
        return self._sprites[mood]

    def body(self) -> Image.Image:
        """The monitor without its screen: shadow, bezel, neck, base. Static."""
        if self._body is not None:
            return self._body
        W, H = self.u(BASE_W), self.u(BASE_H)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))

        # soft shadow under the bezel and the base
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        sd.rounded_rectangle(self.box(4, 56 + 9, 212, 56 + 112 + 5), radius=self.u(14), fill=(10, 10, 12, 60))
        sd.rounded_rectangle(self.box(46, 178 + 3, 170, 192 + 4), radius=self.u(8), fill=(10, 10, 12, 50))
        sh = sh.filter(ImageFilter.GaussianBlur(self.u(7)))
        img.alpha_composite(sh)

        d = ImageDraw.Draw(img)
        # neck and base
        neck = self.box(91, 168, 125, 178)
        for x in range(neck[0], neck[2]):
            k = (x - neck[0]) / max(1, neck[2] - neck[0] - 1)
            c = _lerp((170, 166, 158), (199, 195, 187), 1 - abs(2 * k - 1))
            d.line([(x, neck[1]), (x, neck[3])], fill=c + (255,))
        base = self.box(46, 178, 170, 192)
        bl = Image.new("RGBA", (base[2] - base[0], base[3] - base[1]), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bl)
        for y in range(bl.height):
            c = _lerp((212, 209, 201), (179, 175, 166), y / max(1, bl.height - 1))
            bd.line([(0, y), (bl.width, y)], fill=c + (255,))
        m = Image.new("L", bl.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, bl.width - 1, bl.height - 1), radius=self.u(7), fill=255)
        img.paste(bl, (base[0], base[1]), m)

        # bezel: a darker lower edge, then the face with its gradient and border
        bz = self.box(0, 56, 216, 168)
        edge = (bz[0], bz[1] + self.u(3), bz[2], bz[3] + self.u(3))
        d.rounded_rectangle(edge, radius=self.u(14), fill=(140, 136, 128, 255))
        face = Image.new("RGBA", (bz[2] - bz[0], bz[3] - bz[1]), (0, 0, 0, 0))
        fd = ImageDraw.Draw(face)
        for y in range(face.height):
            c = _lerp((230, 227, 220), (206, 203, 195), y / max(1, face.height - 1))
            fd.line([(0, y), (face.width, y)], fill=c + (255,))
        fm = Image.new("L", face.size, 0)
        ImageDraw.Draw(fm).rounded_rectangle((0, 0, face.width - 1, face.height - 1), radius=self.u(14), fill=255)
        img.paste(face, (bz[0], bz[1]), fm)
        d.rounded_rectangle(bz, radius=self.u(14), outline=(159, 155, 147, 255), width=max(1, self.u(2)))
        # the bright line along the top inside the border
        d.arc((bz[0] + self.u(3), bz[1] + self.u(3), bz[0] + self.u(31), bz[1] + self.u(31)), 180, 270,
              fill=(255, 255, 255, 140), width=max(1, self.u(1.5)))
        d.line([(bz[0] + self.u(17), bz[1] + self.u(3)), (bz[2] - self.u(17), bz[1] + self.u(3))],
               fill=(255, 255, 255, 140), width=max(1, self.u(1.5)))
        self._body = img
        return img

    def screen_fx(self) -> Image.Image:
        """Scan lines and the dark edge of the glass, as one overlay the size of the screen."""
        if self._screen_fx is not None:
            return self._screen_fx
        w, h = self.u(192), self.u(88)
        fx = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        # dark edge: the screen's outline, blurred inward
        edge = Image.new("L", (w, h), 255)
        ImageDraw.Draw(edge).rounded_rectangle((self.u(5), self.u(5), w - self.u(5), h - self.u(5)),
                                               radius=self.u(5), fill=0)
        edge = edge.filter(ImageFilter.GaussianBlur(self.u(7))).point(lambda v: int(v * 0.62))
        fx.putalpha(edge)
        d = ImageDraw.Draw(fx, "RGBA")
        d.rectangle((0, 0, w, h), fill=None)
        # scan lines every 3 base units
        lines = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lines)
        y = 0.0
        while y < 88:
            ld.line([(0, self.u(y)), (w, self.u(y))], fill=(255, 255, 255, 11), width=max(1, self.u(1)))
            y += 3
        fx.alpha_composite(lines)
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=self.u(8), fill=255)
        a = fx.getchannel("A")
        fx.putalpha(ImageChops.multiply(a, m))
        self._screen_fx = fx
        return fx

    # ---- the screen
    def screen(self, name, state, task, seconds, t) -> Image.Image:
        w, h = self.u(192), self.u(88)
        ink = {"failed": INK_FAILED, "stopped": INK_STOPPED}.get(state, INK)
        scr = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(scr, "RGBA")
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=self.u(8), fill=SCREEN + (255,))

        pad_x = 10
        inner_w = 192 - 2 * pad_x
        f_status, f_name, f_task = font(11 * self.k), font(13 * self.k), font(10 * self.k, bold=False)

        # vertical layout: status, name, (task), bar; centred in the screen
        rows = [("status", 13.75), ("name", 16.25)]
        if task:
            rows.append(("task", 12.5))
        if state == "working":
            rows.append(("bar", 6))
        gap = 3
        total = sum(r[1] for r in rows) + gap * (len(rows) - 1)
        y = max(8, (88 - total) / 2)
        pos = {}
        for key, hgt in rows:
            pos[key] = y
            y += hgt + gap

        # --- status row: glyph, spaced word, dots, time at the right
        x = pad_x
        yy = pos["status"]
        cy = yy + 13.75 / 2
        if state == "done":
            pts = [(x + 1, cy), (x + 4, cy + 3.5), (x + 10, cy - 4.5)]
            d.line([(self.u(a), self.u(b)) for a, b in pts], fill=ink + (255,), width=max(1, self.u(2.2)), joint="curve")
            x += 15
        elif state == "failed":
            d.rounded_rectangle((self.u(x + 3.5), self.u(cy - 5), self.u(x + 6), self.u(cy + 1.5)), radius=self.u(1), fill=ink + (255,))
            d.ellipse((self.u(x + 3.3), self.u(cy + 3), self.u(x + 6.2), self.u(cy + 5.9)), fill=ink + (255,))
            x += 13
        elif state == "stopped":
            d.rectangle((self.u(x + 1), self.u(cy - 3.5), self.u(x + 8), self.u(cy + 3.5)), fill=ink + (255,))
            x += 14
        word = STATUS.get(state, STATUS["working"])
        spacing = 0.08 * 11
        px = self.u(x)
        for ch in word:
            d.text((px, self.u(yy + 13.75 / 2)), ch, font=f_status, fill=ink + (255,), anchor="lm")
            px += text_width(f_status, ch) + self.u(spacing)
        if state == "working":
            px += self.u(4)
            for i in range(3):
                a = 0.2 + 0.8 * (0.5 - 0.5 * math.cos(2 * math.pi * (((t - 0.2 * i) % 1.2) / 1.2)))
                r = self.u(1.6)
                cx = px + self.u(i * 5.0)
                d.ellipse((cx - r, self.u(cy + 2.0) - r, cx + r, self.u(cy + 2.0) + r), fill=ink + (int(255 * a),))
        clock = elapsed(seconds) if state == "working" else ""
        if clock:
            d.text((self.u(192 - pad_x), self.u(cy)), clock, font=font(11 * self.k, bold=False),
                   fill=ink + (190,), anchor="rm")

        # --- name row: still if it fits, scrolling if not
        shown = clean_name(name)
        ny = pos["name"]
        nb = (self.u(pad_x), self.u(ny), self.u(pad_x + inner_w), self.u(ny + 16.25))
        nw = nb[2] - nb[0]
        tw = text_width(f_name, shown)
        strip = Image.new("RGBA", (nw, nb[3] - nb[1]), (0, 0, 0, 0))
        sd = ImageDraw.Draw(strip, "RGBA")
        mid = (nb[3] - nb[1]) // 2
        if tw <= nw - (self.u(8) if state == "working" else 0):
            sd.text((0, mid), shown, font=f_name, fill=ink + (255,), anchor="lm")
            if state == "working" and int(t * 2) % 2 == 0:     # the blinking cursor block
                cx = int(tw + self.u(3))
                sd.rectangle((cx, mid - self.u(6), cx + self.u(5), mid + self.u(6)), fill=ink + (255,))
        else:
            period = tw + self.u(LONG_NAME_GAP * 13)           # one name plus its gap
            off = (t * period / 10.0) % period                 # a full lap in about ten seconds
            for rep in (0, 1):
                sd.text((int(-off + rep * period), mid), shown, font=f_name, fill=ink + (255,), anchor="lm")
        scr.alpha_composite(strip, (nb[0], nb[1]))

        # --- what is running
        if task:
            tx = self.u(pad_x)
            for ch in task.upper():
                d.text((tx, self.u(pos["task"] + 6.25)), ch, font=f_task, fill=ink + (165,), anchor="lm")
                tx += text_width(f_task, ch) + self.u(0.6)

        # --- the sliding bar
        if state == "working":
            by = pos["bar"] + 3
            track = (self.u(pad_x), self.u(by), self.u(pad_x + inner_w), self.u(by + 3))
            d.rounded_rectangle(track, radius=self.u(1.5), fill=ink + (41,))
            tw_ = track[2] - track[0]
            head = tw_ * 0.36
            # the head slides from just off the left to just off the right, once every 1.5 s
            hx = track[0] - head + _ease((t % 1.5) / 1.5) * (head * 3.8)
            x0, x1 = max(track[0], hx), min(track[2], hx + head)
            if x1 > x0:
                d.rounded_rectangle((x0, track[1], x1, track[3]), radius=self.u(1.5), fill=ink + (255,))

        scr.alpha_composite(self.screen_fx())
        return scr

    # ---- a whole frame
    def frame(self, name, state="working", task="", seconds=None, t=0.0, since=None) -> Image.Image:
        """One RGBA frame. `t` is the pet's clock in seconds; `since` is how long the
        pet has been in its current state (for the one-off hop and shake)."""
        state = state if state in STATUS else "working"
        since = t if since is None else since
        W, H = self.u(BASE_W), self.u(BASE_H)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))

        # Orin, behind the monitor
        sp = self.sprite(mood_for(state, t))
        dx = shake_offset(state, since)
        dy = bob_offset(state, t, since)
        img.alpha_composite(sp, (self.u(59 + OX + dx), self.u(0 + OY + dy)))

        # the monitor over him, then the screen on it
        img.alpha_composite(self.body())
        scr = self.screen(name, state, task, seconds, t)
        # a finished pet's glass glows briefly (three pulses)
        if state == "done" and since < 4.8:
            g = 0.5 - 0.5 * math.cos(2 * math.pi * ((since % 1.6) / 1.6))
            glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            gb = self.box(12, 68, 204, 156)
            ImageDraw.Draw(glow).rounded_rectangle(gb, radius=self.u(8), fill=INK + (int(150 * g),))
            img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(self.u(7))))
        img.alpha_composite(scr, (self.u(12 + OX), self.u(68 + OY)))

        # the LED, then his paws on top
        d = ImageDraw.Draw(img, "RGBA")
        lit = state != "working" or int(t / 0.6) % 2 == 0
        if lit:
            c = LED[state]
            cx, cy = self.u(198.5 + OX), self.u(160.5 + OY)
            r = self.u(2.5)
            d.ellipse((cx - r * 2, cy - r * 2, cx + r * 2, cy + r * 2), fill=c + (50,))
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=c + (255,))
        for i, left in enumerate((53, 137)):
            py = 177 + paw_offset(state, t, i)
            d.ellipse(self.box(left, py, left + 26, py + 16), fill=BLACK + (255,))

        if self.k != self.scale:                               # shrink the supersampled drawing
            img = img.resize(self.size, Image.LANCZOS)
        return img
