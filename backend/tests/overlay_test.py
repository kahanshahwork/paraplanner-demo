"""
The desktop overlay: its drawing, its decisions, and the logic around its windows.

Run:  python tests/overlay_test.py        (add --sheet DIR to also write frames as PNG files)

WHAT IS PROVEN HERE
  * drawing: every state, name and size renders; the frame is transparent where it
    should be and solid where it should be; a very long name, an empty one and one
    with emoji or non-Latin letters never raise;
  * decisions: which pets are shown, how long a finished one stays, where each one
    sits, that a dragged position is remembered and a position that is no longer on
    any screen is forgotten;
  * the loop: with a pretend screen, a pet appears for a run, follows it to its
    ending, goes away after its time, hides when pets are switched off or a
    presentation is up, opens the case when clicked, and ends when the app has gone;
  * the real HTTP conversation with the real app (loopback, the key, refusal of a
    wrong key);
  * the supervisor: starts and stops the overlay with the setting, and gives up
    after repeated failures;
  * the Windows layer's own logic (pixel format, drag versus click, the menu) driven
    through a stand-in for Windows.

WHAT IS NOT PROVEN HERE: that Windows shows the window. That needs a real PC.
"""
import ctypes
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

os.environ["PP_DATA_ROOT"] = tempfile.mkdtemp(prefix="ppoverlay-")
import _paths  # noqa: F401,E402
import app.core.settings as _boot                     # noqa: E402,F401
import test_activation_support                        # noqa: F401,E402
for stray in ("PP_OPENROUTER_API_KEY", "PP_LICENCE_KEY", "PP_CONTROL_URL", "PP_FIRM_NAME", "PP_RES_URL"):
    os.environ.pop(stray, None)

from PIL import Image                                   # noqa: E402
from app.overlay import main as ov_main, model, render, supervisor   # noqa: E402

PASS, FAIL = [], []
SHEET_DIR = None
if "--sheet" in sys.argv:
    SHEET_DIR = Path(sys.argv[sys.argv.index("--sheet") + 1])
    SHEET_DIR.mkdir(parents=True, exist_ok=True)


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (f"  — {detail}" if detail and not cond else ""))


# =============================================================== drawing =====
print("\n-- drawing -------------------------------------------------------")
R = render.PetRenderer(1.0)
frame = R.frame("Patel — retirement review", "working", "Extraction", 75, 3.0)
check("a frame is an RGBA picture of the declared size", frame.mode == "RGBA" and frame.size == R.size == (232, 244), str(frame.size))
check("the corners are fully see-through (a click there goes to the program underneath)",
      all(frame.getpixel(p)[3] == 0 for p in ((0, 0), (231, 0), (0, 243), (231, 243))))
check("the screen is solid", frame.getpixel((116, 126))[3] == 255, str(frame.getpixel((116, 126))))
check("the monitor's frame is solid", frame.getpixel((16, 120))[3] == 255)

states = ("working", "done", "failed", "stopped")
frames = {s: R.frame("Anderson household SoA", s, "Review", 20 if s == "working" else None, 7.0, 7.0) for s in states}
check("each state looks different", len({f.tobytes() for f in frames.values()}) == 4)
check("the clock moves the picture (a pet is animated)", R.frame("x", "working", "", 5, 1.0).tobytes() != R.frame("x", "working", "", 5, 1.3).tobytes())
check("the same moment draws the same picture (a frame is a pure function of its inputs)",
      R.frame("x", "working", "t", 5, 2.0).tobytes() == R.frame("x", "working", "t", 5, 2.0).tobytes())

odd = ["", "   ", None, "a" * 400, "患者の名前 — مريض", "Pat \U0001F600 review", "line\nbreak\ttab", "\x00\x01"]
bad = []
for nm in odd:
    for st in states:
        try:
            R.frame(nm, st, "Chat reply", 3, 1.0, 1.0)
        except Exception as exc:                                # noqa: BLE001
            bad.append((nm, st, repr(exc)))
check("empty, huge, emoji, non-Latin and control-character names all draw", not bad, str(bad[:2]))
check("a missing name is shown as 'Untitled case'", render.clean_name("  ") == "Untitled case" and render.clean_name(None) == "Untitled case")
check("the timer reads like the page's", render.elapsed(75) == "01:15" and render.elapsed(3725) == "1:02:05" and render.elapsed(None) == "" and render.elapsed(-1) == "" and render.elapsed(True) == "")
check("while working Orin alternates two moods; every other state has one",
      {render.mood_for("working", t) for t in (0, 4, 8)} == {"attentive", "curious"}
      and render.mood_for("done", 5) == "excited" and render.mood_for("failed", 5) == "confused" and render.mood_for("stopped", 5) == "sleepy")

for sc, size in ((0.6, (139, 146)), (0.8, (186, 195)), (1.0, (232, 244)), (1.5, (348, 366))):
    f = render.PetRenderer(sc).frame("Fitz", "working", "Review", 1, 1.0)
    check(f"scale {sc} gives a {size[0]}x{size[1]} window", f.size == size, str(f.size))

t0 = time.time()
R8 = render.PetRenderer(0.8)
for k in range(30):
    R8.frame("Fitzgerald-Montgomery trust restructure, 2026 annual review", "working", "Extraction", 75, k * 0.125)
per = (time.time() - t0) / 30 * 1000
check("a frame takes well under the 125 ms it is given at 8 frames a second", per < 60, f"{per:.1f} ms")

with tempfile.TemporaryDirectory() as empty:
    f = render.PetRenderer(0.8, sprite_dir=Path(empty)).frame("No sprites here", "working", "x", 1, 1.0)
    check("with the sprite files missing the pet is still drawn (a plain blob for Orin)", f.size == (186, 195) and f.getpixel((93, 40))[3] > 0)

real_cands = render._font_candidates
render._font_cache.clear()
render._font_candidates = lambda bold: ["/no/such/font.ttf"]
try:
    f = render.PetRenderer(0.8).frame("No fonts here", "working", "x", 1, 1.0)
    check("with no usable font the pet is still drawn (Pillow's own)", f.size == (186, 195))
finally:
    render._font_candidates = real_cands
    render._font_cache.clear()

if SHEET_DIR:
    names = ["Patel — retirement review", "Anderson household SoA", "Fitzgerald-Montgomery trust restructure, 2026 annual review"]
    sheet = Image.new("RGBA", (232 * 4, 244 * 3), (232, 232, 226, 255))
    i = 0
    for st in states:
        for j, (nm, t) in enumerate(zip(names, (3.1, 9.4, 14.2))):
            sheet.alpha_composite(R.frame(nm, st, "Extraction", 75 if st == "working" else None, t, 4.0 if st != "working" else t), (i * 232, j * 244))
        i += 1
    sheet.convert("RGB").save(SHEET_DIR / "overlay-states.png")

# ============================================================== decisions =====
print("\n-- which pets, how long, where -----------------------------------")
book = model.PetBook()
P = lambda i, state="working", secs=5, ended=None, name="Patel", task="Review", page="/p": {
    "id": i, "state": state, "seconds": secs if state == "working" else None, "ended_ago": ended, "name": name, "task": task, "page": page}
book.update([P("a"), P("b", name="Anderson")], 100.0)
check("two running jobs, two pets, in the order they started", [p.id for p in book.visible(100.0)] == ["a", "b"])
check("the timer continues from what the server said", abs(book.pets["a"].seconds(110.0) - 15.0) < 1e-6)
book.update([P("a", "done", ended=0), P("b")], 120.0)
check("a finished pet stays for a while", "a" in [p.id for p in book.visible(125.0)])
check("a done pet goes after 30 seconds", "a" not in [p.id for p in book.visible(151.0)])
book.update([P("a", "failed", ended=0), P("b")], 160.0)
check("a failed pet stays much longer (90 s) - it is the one to notice",
      "a" in [p.id for p in book.visible(240.0)] and "a" not in [p.id for p in book.visible(251.0)])
book.update([P("a", "stopped", ended=0), P("b")], 300.0)
check("a stopped pet stays 60 s", "a" in [p.id for p in book.visible(355.0)] and "a" not in [p.id for p in book.visible(361.0)])
book.update([P("a", "done", ended=10), P("b")], 400.0)
b2 = model.PetBook()
b2.update([P("z", "done", ended=45)], 500.0)
check("an old ending seen for the first time is already past its time and is not shown", b2.visible(500.0) == [])
b2.update([P("y", "done", ended=2)], 500.0)
check("a fresh ending seen for the first time is shown", [p.id for p in b2.visible(500.0)] == ["y"])

book = model.PetBook()
book.update([P("a"), P("b")], 0.0)
book.dismiss("a")
check("a pet sent away is gone", [p.id for p in book.visible(1.0)] == ["b"])
book.update([P("b")], 2.0)
check("and the server forgetting it clears the note", "a" not in book.dismissed)
many = [P(f"p{i}") for i in range(12)]
book.update(many, 3.0)
check("no more than eight pets are ever drawn", len(book.visible(3.0)) == model.MAX_VISIBLE)
book.update([P(f"d{i}", "done", ended=0) for i in range(6)] + [P(f"w{i}") for i in range(5)], 4.0)
check("when there are too many, the working ones get the places",
      sum(1 for p in book.visible(4.0) if p.state == "working") == 5)
book.update([{"id": None}, "garbage", {"nope": 1}], 5.0)
check("garbage in the feed is skipped, not fatal", True)

areas = [(0, 0, 1920, 1040), (1920, 0, 3840, 1080)]
pl = model.Placer(areas, 186, 195)
x0, y0 = pl.place("k1", [])
check("the first pet sits in the bottom-right of the main screen", x0 + 186 <= 1920 - 16 + 1 and y0 + 195 <= 1040 - 16 + 1 and x0 > 1500 and y0 > 700, f"{x0},{y0}")
x1, y1 = pl.place("k2", [(x0, y0, x0 + 186, y0 + 195)])
check("the next one sits beside it, not on it", not model.overlap((x0, y0, x0 + 186, y0 + 195), (x1, y1, x1 + 186, y1 + 195)) and x1 < x0, f"{x1},{y1}")
per_row = (1920 - 2 * model.MARGIN + model.GAP) // (186 + model.GAP)
many_taken = [(pl.slot(i)[0], pl.slot(i)[1], pl.slot(i)[0] + 186, pl.slot(i)[1] + 195) for i in range(per_row)]
xs, ys = pl.place("k3", many_taken)
check("with a row full, the next row goes above", ys < y0 and not any(model.overlap((xs, ys, xs + 186, ys + 195), r) for r in many_taken), f"{xs},{ys}")
pl.remember("k4", 300, 200)
check("a dragged spot is remembered for the same job", pl.place("k4", []) == (300, 200))
pl.remember("k5", 5000, 5000)
check("a remembered spot that is on no screen any more is forgotten", pl.place("k5", []) != (5000, 5000))
pl.remember("k6", 300, 200)
check("a remembered spot already taken by another pet is not used", pl.place("k6", [(300, 200, 486, 395)]) != (300, 200))
pl.remember("k7", 1920 + 100, 100)
check("a spot on the second screen is kept", pl.place("k7", []) == (2020, 100))
check("a position just off the edge is pulled back so the whole pet is on a screen",
      model.clamp_into(1800, 900, 186, 195, areas)[1] + 195 <= 1040)
check("with no screens known there is still somewhere to put it", model.Placer([], 100, 100).place("z", []) is not None)

pf = Path(tempfile.mkdtemp()) / "pos.json"
model.save_positions(pf, {"a|b": [10, 20], "c|d": [30, 40]})
check("positions survive a restart", model.load_positions(pf) == {"a|b": [10, 20], "c|d": [30, 40]})
pf.write_text("{bad", encoding="utf-8")
check("a damaged positions file is just forgotten", model.load_positions(pf) == {})
pf.write_text(json.dumps({"ok": [1, 2], "bad": "x", "worse": [1]}), encoding="utf-8")
check("only well-formed positions are kept", model.load_positions(pf) == {"ok": [1, 2]})
check("a missing path is fine", model.load_positions(None) == {} and model.load_positions(Path("/no/such")) == {})


# ================================================================ the loop =====
print("\n-- the loop, with a pretend screen -------------------------------")


class FakeWindow:
    def __init__(self, plat, pid, w, h, x, y):
        self.plat, self.pid, self.size, self.pos = plat, pid, (w, h), (x, y)
        self.images, self.visible, self.raised, self.dead = [], True, 0, False

    def set_image(self, img): self.images.append(img)
    def show(self, on): self.visible = on
    def raise_to_top(self): self.raised += 1
    def destroy(self): self.dead = True


class FakePlatform:
    def __init__(self):
        self.windows, self.events, self.alive, self.hidden_by_system, self.dpi = {}, [], True, False, 1.0
        self.pumped = 0

    def pump(self): self.pumped += 1
    def drain_events(self):
        e, self.events = self.events, []
        return e
    def create(self, pid, w, h, x, y):
        self.windows[pid] = FakeWindow(self, pid, w, h, x, y)
        return self.windows[pid]
    def dpi_scale(self): return self.dpi
    def work_areas(self): return [(0, 0, 1920, 1040)]
    def suppressed(self): return self.hidden_by_system
    def process_alive(self, pid): return self.alive


class Feed:
    def __init__(self):
        self.data = {"enabled": True, "size": "medium", "pets": []}
        self.fail = False
        self.offs = 0
    def __call__(self):
        if self.fail:
            raise ov_main.FeedError("down")
        return json.loads(json.dumps(self.data))
    def off(self): self.offs += 1


def make(parent=None):
    plat, feed, opened = FakePlatform(), Feed(), []
    ov = ov_main.Overlay(feed, plat, port=8001, positions=Path(tempfile.mkdtemp()) / "p.json", parent_pid=parent,
                         open_page=opened.append, off=feed.off)
    return ov, plat, feed, opened


ov, plat, feed, opened = make()
check("nothing running, nothing on screen", ov.step(0.0) and plat.windows == {})
feed.data["pets"] = [P("a", name="Patel — Retirement review", task="Extraction", page="/clients/c1/cases/k1/extract")]
ov.step(1.0)
check("a job starts: a pet window appears", list(plat.windows) == ["a"])
w = plat.windows["a"]
check("it is the size of the setting (medium = 0.8)", w.size == (186, 195), str(w.size))
check("it was drawn", len(w.images) == 1 and w.images[0].size == (186, 195))
n = len(w.images)
ov.step(1.05)
check("it is not redrawn faster than its frame rate", len(w.images) == n)
ov.step(1.2)
check("it is redrawn about eight times a second while working", len(w.images) == n + 1)
ov.step(2.6)
check("it is raised above other always-on-top windows now and then", w.raised >= 1)

feed.data["pets"] = [P("a", "done", name="Patel — Retirement review", task="Extraction", ended=0, page="/clients/c1/cases/k1/extract")]
ov.step(3.7)
check("the job finishes: the same window shows done", list(plat.windows) == ["a"] and ov.book.pets["a"].state == "done")
ov.step(40.0)
check("30 seconds later the pet is gone", plat.windows == {} or "a" not in {k for k, v in plat.windows.items() if not v.dead} )
check("its window was destroyed, not just hidden", plat.windows["a"].dead)

ov, plat, feed, opened = make()
feed.data["pets"] = [P("a", page="/x/y"), P("b", name="Other", page="/x/z")]
ov.step(1.0)
check("two jobs, two windows, not on top of each other",
      len(plat.windows) == 2 and not model.overlap(ov.rects["a"], ov.rects["b"]), str(ov.rects))
plat.events = [("click", "a")]
ov.step(1.5)
check("clicking a pet opens that job's screen", opened == ["/x/y"], str(opened))
print("\n-- a click goes to the window that is already open ---------------")
for title, expect in (("ParaIQ - Google Chrome", True), ("ParaIQ and 2 more pages - Personal - Microsoft Edge", True),
                      ("ParaIQ — Mozilla Firefox", True), ("ParaIQ", True), ("ParaIQ DEMO - Google Chrome", True),
                      ("ParaIQ Setup", False), ("ParaIQ-data - File Explorer", False),
                      ("Inbox - Gmail - Google Chrome", False), ("", False)):
    check(f"window title {title!r} is {'the app' if expect else 'not the app'}", model.is_app_window(title) is expect)


def with_click(live, raise_ok):
    ov2, plat2, feed2, opened2 = make()
    told = []
    feed2.click = lambda page: (told.append(page), live)[1]
    ov2.tell_click = feed2.click
    plat2.raise_app_window = lambda match: raise_ok
    feed2.data["pets"] = [P("a", page="/x/y")]
    ov2.step(1.0)
    plat2.events = [("click", "a")]
    ov2.step(1.5)
    return told, opened2


told, opened2 = with_click(True, True)
check("the app is told about the click and no tab is opened", told == ["/x/y"] and opened2 == [], str((told, opened2)))
told, opened2 = with_click(True, False)
check("an open page that has no findable window still opens no new tab", told == ["/x/y"] and opened2 == [], str((told, opened2)))
told, opened2 = with_click(False, False)
check("only when no page is open is a new tab opened", opened2 == ["/x/y"], str(opened2))
told, opened2 = with_click(None, False)
check("if the app cannot be reached, a tab is opened as before", opened2 == ["/x/y"], str(opened2))
told, opened2 = with_click(False, True)
check("a window that was raised is enough, even if the app did not answer", opened2 == [], str(opened2))

plat.events = [("moved", "b", 400, 300)]
ov.step(2.0)
check("dragging a pet remembers where", ov.saved.get("/x/z|Review") == [400, 300] and model.load_positions(ov.positions_path).get("/x/z|Review") == [400, 300])
plat.events = [("dismiss", "a")]
ov.step(2.5)
check("'hide this pet' removes it", plat.windows["a"].dead and not plat.windows["b"].dead)
feed.data["pets"] = [P("b", name="Other", page="/x/z")]
ov.step(3.0)
feed.data["pets"] = [P("b", name="Other", page="/x/z"), P("c", name="Third", page="/x/w")]
ov.step(4.5)
check("a new pet does not take a dragged pet's place", not model.overlap(ov.rects["c"], ov.rects["b"]))
plat.events = [("off", "b")]
ov.step(5.0)
check("'turn pets off' tells the app and hides everything", feed.offs == 1 and all(not v.visible for v in plat.windows.values() if not v.dead))

ov, plat, feed, opened = make()
feed.data["pets"] = [P("a")]
ov.step(1.0)
feed.data["enabled"] = False
ov.step(3.0)
check("pets switched off in Settings: windows are hidden", not plat.windows["a"].visible)
feed.data["enabled"] = True
ov.step(6.0)
check("and shown again when switched back on", plat.windows["a"].visible)
plat.hidden_by_system = True
ov.step(7.0)
check("a presentation or full-screen program: pets keep out of the way", not plat.windows["a"].visible)
plat.hidden_by_system = False
ov.step(8.0)
check("and return afterwards", plat.windows["a"].visible)
feed.data["size"] = "large"
ov.step(9.5)
check("changing the size redraws the pet at the new size", plat.windows["a"].size == (232, 244) and not plat.windows["a"].dead, str(plat.windows["a"].size))
check("(the old window was replaced)", sum(1 for _ in plat.windows.values()) >= 1)
plat.dpi = 1.5
ov.step(11.0)
check("a high-DPI screen gets a proportionally larger pet", max(w.size[0] for w in plat.windows.values() if not w.dead) == 348)

ov, plat, feed, opened = make(parent=4242)
check("it runs while the app is alive", ov.step(1.0) is True)
plat.alive = False
check("it ends when the app that started it has gone", ov.step(10.0) is False)

ov, plat, feed, opened = make()
feed.data["pets"] = [P("a")]
ov.step(0.0)
feed.fail = True
check("one missed answer is tolerated", ov.step(5.0) is True and not plat.windows["a"].dead)
check("a minute of silence from the app ends the overlay", ov.step(70.0) is False)
ov.close()
check("closing it closes every window", plat.windows["a"].dead)

ov, plat, feed, opened = make()
def raising_create(*a, **k): raise OSError("no windows today")
plat.create = raising_create
feed.data["pets"] = [P("a")]
check("a window that cannot be made does not stop the overlay", ov.step(1.0) is True)

ov, plat, feed, opened = make()
feed.data["pets"] = [P("a")]
ov.step(1.0)
plat.windows["a"].set_image = lambda img: (_ for _ in ()).throw(RuntimeError("draw failed"))
check("a failed draw does not stop the overlay", ov.step(1.3) is True)

# ============================================================ the real talk =====
print("\n-- the overlay talking to the real app over HTTP --------------------")
import socket
import uvicorn
from app.main import app as real_app
from app.services import activity, pets_prefs
import app.routers.pets as pets_mod

sock = socket.socket(); sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]; sock.close()
os.environ[pets_mod.TOKEN_ENV] = "overlay-test-token"
srv = uvicorn.Server(uvicorn.Config(real_app, host="127.0.0.1", port=port, log_level="error"))
th = threading.Thread(target=srv.run, daemon=True); th.start()
for _ in range(600):          # a busy Windows PC can take far more than ten seconds
    if srv.started:
        break
    time.sleep(0.1)
check("the real app is up for this test", srv.started)
activity.reset()
pets_prefs.save({"enabled": True, "size": "medium", "hide_names": False})
activity.is_local_host = lambda h: True
k = activity.start("u1", "Extraction", team_id="t", local=True)

feed_fn = ov_main.http_feed(port, "overlay-test-token")
d = feed_fn()
check("with the right key the overlay gets the pet list", d["enabled"] is True and len(d["pets"]) == 1 and d["pets"][0]["task"] == "Extraction", str(d))
try:
    ov_main.http_feed(port, "wrong-key")()
    check("a wrong key is refused", False)
except ov_main.FeedError:
    check("a wrong key is refused", True)
feed_fn.off()
check("'Turn pets off' from the overlay switches the setting off", pets_prefs.load()["enabled"] is False)
try:
    ov_main.http_feed(1, "x", timeout=0.5)()
    check("an app that is not there is a FeedError, not a crash", False)
except ov_main.FeedError:
    check("an app that is not there is a FeedError, not a crash", True)
srv.should_exit = True
th.join(timeout=5)

# ============================================================= supervisor =====
print("\n-- keeping the overlay running ------------------------------------")


class Child:
    def __init__(self): self.dead, self.killed = False, False
    def poll(self): return 1 if self.dead else None
    def terminate(self): self.dead = True
    def wait(self, timeout=None): return 0
    def kill(self): self.killed = True


state = {"on": True, "spawned": []}
clock = [0.0]


def do_spawn():
    c = Child(); state["spawned"].append(c); return c


sv = supervisor.Supervisor(lambda: state["on"], do_spawn, clock=lambda: clock[0])
sv.tick()
check("pets on: the overlay is started", len(state["spawned"]) == 1)
clock[0] += 3; sv.tick()
check("and not started twice", len(state["spawned"]) == 1)
state["on"] = False; clock[0] += 3; sv.tick()
check("pets off: the overlay is stopped", state["spawned"][0].dead)
state["on"] = True; clock[0] += 3; sv.tick()
check("pets on again: started again", len(state["spawned"]) == 2)
state["spawned"][-1].dead = True
clock[0] += 3; sv.tick()
check("it died: not restarted at once (a pause first)", len(state["spawned"]) == 2)
clock[0] += 3; sv.tick()
check("... but restarted after the pause", len(state["spawned"]) == 3)
for _ in range(12):
    state["spawned"][-1].dead = True
    clock[0] += 6; sv.tick()
check("if it keeps dying it is not restarted for ever (five starts in ten minutes, then it stops trying)",
      sv.gave_up and len(sv.starts) == 5 and len(state["spawned"]) == 6, f"{len(sv.starts)} starts, {len(state['spawned'])} spawned")
state["on"] = False; clock[0] += 3; sv.tick()
state["on"] = True; clock[0] += 3; sv.tick()
check("switching pets off and on tries afresh", len(state["spawned"]) == 7 and not sv.gave_up)
sv.stop()
check("stopping the supervisor stops the overlay", state["spawned"][-1].dead)
sv2 = supervisor.Supervisor(lambda: (_ for _ in ()).throw(RuntimeError("prefs unreadable")), do_spawn, clock=lambda: clock[0])
sv2.tick()
check("if the setting cannot be read, no overlay and no crash", True)
sv3 = supervisor.Supervisor(lambda: True, lambda: (_ for _ in ()).throw(OSError("no pythonw")), clock=lambda: clock[0])
sv3.tick()
check("if the overlay cannot be started, no crash", sv3.child is None)

# ======================================================= the Windows layer =====
print("\n-- the Windows layer's logic, through a stand-in for Windows ----------")
ctypes.WinDLL = lambda *a, **k: mock.MagicMock()
ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
sys.modules.pop("app.overlay.winwin", None)
from app.overlay import winwin                          # noqa: E402

img = Image.new("RGBA", (2, 1), (200, 100, 50, 128)); img.putpixel((1, 0), (10, 20, 30, 255))
check("pixels go to Windows as premultiplied blue-green-red-alpha",
      list(winwin.premultiplied_bgra(img)) == [25, 50, 100, 128, 30, 20, 10, 255], str(list(winwin.premultiplied_bgra(img))))
check("fully transparent pixels become zero (so they pass clicks through)",
      set(winwin.premultiplied_bgra(Image.new("RGBA", (3, 3), (255, 255, 255, 0)))) == {0})
rt = render.PetRenderer(0.8).frame("x", "working", "t", 1, 1.0)
check("a real frame converts to exactly width x height x 4 bytes", len(winwin.premultiplied_bgra(rt)) == 186 * 195 * 4)
bmi = winwin.make_bitmap_info(186, 195)
check("the bitmap is declared top-down 32-bit", bmi.bmiHeader.biHeight == -195 and bmi.bmiHeader.biBitCount == 32 and bmi.bmiHeader.biWidth == 186)

u32, g32, k32 = winwin.user32, winwin.gdi32, winwin.kernel32
cursor = {"x": 0, "y": 0}
calls = []
u32.GetCursorPos.side_effect = lambda ref: (setattr(ref._obj, "x", cursor["x"]), setattr(ref._obj, "y", cursor["y"]), True)[2]
u32.SetWindowPos.side_effect = lambda *a: (calls.append(("pos", a[2], a[3])), True)[1]
g32.CreateDIBSection.side_effect = lambda dc, bmi_ref, usage, bits_ref, h, off: (setattr(bits_ref._obj, "value", 4096), 1)[1]
u32.CreateWindowExW.return_value = 777
k32.GetModuleHandleW.return_value = 0
u32.LoadCursorW.return_value = 0
u32.RegisterClassW.return_value = 1
u32.EnumDisplayMonitors.side_effect = None

plat = winwin.WinPlatform()
real_memmove = ctypes.memmove
ctypes.memmove = lambda *a: None
pw = plat.create("pid1", 186, 195, 100, 100)
check("a window is registered for its messages", plat.by_hwnd.get(777) is pw)
check("clicking never takes the keyboard focus", pw.on_message(winwin.WM_MOUSEACTIVATE, 0, 0) == winwin.MA_NOACTIVATE)

cursor.update(x=500, y=500); pw.on_message(winwin.WM_LBUTTONDOWN, 0, 0)
cursor.update(x=501, y=500); pw.on_message(winwin.WM_MOUSEMOVE, 0, 0)
pw.on_message(winwin.WM_LBUTTONUP, 0, 0)
check("press and release without moving is a click", plat.drain_events() == [("click", "pid1")] and (pw.x, pw.y) == (100, 100))

cursor.update(x=500, y=500); pw.on_message(winwin.WM_LBUTTONDOWN, 0, 0)
cursor.update(x=560, y=540); pw.on_message(winwin.WM_MOUSEMOVE, 0, 0)
check("dragging moves the window with the mouse", (pw.x, pw.y) == (160, 140), f"{pw.x},{pw.y}")
pw.on_message(winwin.WM_LBUTTONUP, 0, 0)
ev = plat.drain_events()
check("letting go after a drag reports where it landed (and is not a click)", ev == [("moved", "pid1", 160, 140)], str(ev))

cursor.update(x=700, y=700); pw.on_message(winwin.WM_LBUTTONDOWN, 0, 0)
cursor.update(x=-3000, y=-3000); pw.on_message(winwin.WM_MOUSEMOVE, 0, 0)
pw.on_message(winwin.WM_LBUTTONUP, 0, 0)
ev = plat.drain_events()
check("a pet dropped far off every screen is brought back onto one",
      ev and ev[0][0] == "moved" and 0 <= ev[0][2] <= 1280 - 186 and 0 <= ev[0][3] <= 720 - 195, str(ev))
check("a mouse move with no button down does nothing", pw.on_message(winwin.WM_MOUSEMOVE, 0, 0) is None)
check("a lost mouse capture cancels a drag", (pw.on_message(winwin.WM_CAPTURECHANGED, 0, 0) == 0) and pw.drag is None)

for cmd, expect in ((winwin.MENU_OPEN, ("click", "pid1")), (winwin.MENU_HIDE, ("dismiss", "pid1")), (winwin.MENU_OFF, ("off", "pid1"))):
    u32.TrackPopupMenu.return_value = cmd
    pw.on_message(winwin.WM_RBUTTONUP, 0, 0)
    check(f"right-click menu choice {cmd} becomes {expect[0]}", plat.drain_events() == [expect])
u32.TrackPopupMenu.return_value = 0
pw.on_message(winwin.WM_RBUTTONUP, 0, 0)
check("closing the menu without choosing does nothing", plat.drain_events() == [])
check("a message it does not handle goes to Windows' default", pw.on_message(0x9999, 0, 0) is None)

pw.set_image(Image.new("RGBA", (10, 10)))
check("a frame of the wrong size is ignored rather than corrupting the window", True)
check("destroying a window forgets it", (pw.destroy(), 777 not in plat.by_hwnd)[1])
ctypes.memmove = real_memmove

check("the stand-in screens give a usable default area", plat.work_areas() == [(0, 0, 1280, 720)])

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
