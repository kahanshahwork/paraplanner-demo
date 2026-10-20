"""
launcher.pyw — start ParaIQ, put it in the system tray, open the browser.

.pyw, not .py: run with pythonw.exe this never creates a console window. A
black terminal sitting behind the browser gets closed by somebody tidying their
desktop, and closing it kills the server for the whole office.

WHAT THIS HAS TO GET RIGHT, AND WHY EACH ONE MATTERS

  One instance only. Double-clicking the shortcut twice would otherwise start a
  second server, which fails to bind port 8000 and dies silently — leaving the
  person convinced the app is broken while it runs perfectly in front of them.

  A visible way to stop. Without a tray icon the only way to shut the server
  down is Task Manager, and "end the pythonw.exe task" is not an instruction
  anyone should have to give a financial adviser over the phone.

  The LAN address, copyable. This machine serves the whole office; colleagues
  need http://<this-machine>:8000 and asking them to find their own hostname
  is a support call every time somebody new joins.

  Failure that is visible. If the port is taken or the app cannot import, this
  says so in a message box. A launcher that exits silently is indistinguishable
  from a shortcut that does nothing.
"""
from __future__ import annotations

import ctypes
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE / "backend"

# WHICH ParaIQ THIS IS (live or demo) comes from backend/channel.json, read by
# app/channel.py. Port, single-instance lock and log folder all follow it, so a
# live app and a demo app can run on one PC without refusing to start each other.
# The path is added first because this file runs outside the app package.
sys.path.insert(0, str(BACKEND))
try:
    from app import channel as _channel      # noqa: E402
    CHANNEL = _channel.current()
except Exception as _exc:                    # noqa: BLE001
    # With pythonw there is no console, so a damaged channel.json would otherwise
    # be a shortcut that silently does nothing. Say what is wrong, then stop.
    ctypes.windll.user32.MessageBoxW(
        None, "ParaIQ cannot tell whether it is the live app or the demo app, "
              f"so it will not start.\n\n{_exc}", "ParaIQ", 0x10)
    sys.exit(1)

PORT = CHANNEL.port
TITLE = CHANNEL.app_name

# Bound on all interfaces because one machine serves the office. The frontend
# is served by this same process, so the browser's origin and the API's origin
# match and CORS never applies — see the note at the top of app/main.py.
HOST = "0.0.0.0"

# Beside the app is wrong: the app lives in Program Files, which a standard user
# cannot write to. LOCALAPPDATA always belongs to whoever is running it.
# Folder name unchanged: a support call that has already been told where the
# log lives should not need re-telling because the product was renamed.
LOG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / CHANNEL.log_dir
LOG_FILE = LOG_DIR / "launcher.log"


def redirect_output() -> None:
    """Give the process real stdout and stderr, and keep a log.

    TWO PROBLEMS, ONE FIX.

    pythonw.exe runs with sys.stdout and sys.stderr set to None. Uvicorn's
    default log formatter calls sys.stdout.isatty() to decide whether to use
    colour, which raises AttributeError on None — and logging.config reports
    that as "ValueError: Unable to configure formatter 'default'". The message
    names a formatter and the cause is a missing console, which is why it reads
    as unrelated to anything.

    Separately: with no console there is nowhere for a traceback to go. On a
    firm's machine that means a shortcut that does nothing, with no way to find
    out why. A log file answers both — it satisfies isatty() and it is the only
    diagnostic that survives.
    """
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        # Truncated each run on purpose. This is "what happened this time",
        # not an audit trail, and an unbounded log on a machine nobody
        # administers eventually becomes its own problem.
        # THE PREVIOUS RUN'S LOG IS KEPT as launcher.prev.log. The file is still
        # rewritten each run (an unbounded log on a machine nobody administers
        # becomes its own problem), but "it failed yesterday and somebody
        # restarted it today" no longer destroys the only evidence. The
        # longer-lived, rotating record is in the data folder (_logs).
        try:
            if LOG_FILE.exists():
                os.replace(LOG_FILE, LOG_DIR / "launcher.prev.log")
        except OSError:
            pass
        stream = open(LOG_FILE, "w", encoding="utf-8", buffering=1)
        sys.stdout = stream
        sys.stderr = stream
        print(f"{TITLE} launcher — {time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"app folder: {HERE}")
    except Exception:                          # noqa: BLE001
        # A read-only or full disk must not stop the app starting. io.StringIO
        # has isatty(), so uvicorn is satisfied even with nowhere to write.
        import io
        sys.stdout = sys.stderr = io.StringIO()


def open_url() -> str:
    """The address to open: this app, with the screen build in the query string.

    A browser may answer a plain http://localhost:8000/ from its own cache
    without asking this server, and a cached page from an older build is the old
    screens under a new version number. A different URL cannot be answered from
    that cache, so the very first page after every launch comes from the server.
    The page removes the parameter again once it has loaded.
    """
    token = str(int(time.time()))
    try:
        import json
        info = json.loads((HERE / "frontend" / "dist" / "build.json").read_text(encoding="utf-8"))
        token = str(info.get("ui_build") or token)
    except Exception:                          # noqa: BLE001
        pass
    from urllib.parse import quote
    return f"http://localhost:{PORT}/?ui={quote(token)}"


def message(title: str, body: str, error: bool = False) -> None:
    """A message box, because there is no console to print to."""
    flags = 0x10 if error else 0x40          # MB_ICONERROR / MB_ICONINFORMATION
    ctypes.windll.user32.MessageBoxW(None, body, title, flags)


def already_running() -> bool:
    """A named mutex, held for the life of the process.

    A port check alone would race: two shortcuts opened together both find the
    port free, both start, and one dies. The mutex is decided by Windows before
    either gets that far.
    """
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, "Global\\" + CHANNEL.mutex)
    return kernel32.GetLastError() == 183     # ERROR_ALREADY_EXISTS


def port_busy() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def lan_url() -> str:
    """The address a colleague types. Hostname, not the IP.

    A DHCP lease changes and the IP goes stale; the machine name does not. If
    the name cannot be resolved this falls back to the address, which is at
    least correct today.
    """
    name = socket.gethostname()
    try:
        socket.gethostbyname(name)
        return f"http://{name}:{PORT}"
    except Exception:                          # noqa: BLE001
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))     # no packet is sent; this just
                return f"http://{s.getsockname()[0]}:{PORT}"   # picks the route
        except Exception:                      # noqa: BLE001
            return f"http://localhost:{PORT}"


def copy_to_clipboard(text: str) -> None:
    try:
        import subprocess
        subprocess.run("clip", input=text.encode("utf-16le"), check=False,
                       creationflags=0x08000000)   # CREATE_NO_WINDOW
    except Exception:                          # noqa: BLE001
        pass


class Server:
    def __init__(self) -> None:
        self.server = None
        self.error: str | None = None

    def run(self) -> None:
        try:
            sys.path.insert(0, str(BACKEND))
            os.chdir(BACKEND)
            import uvicorn
            from app.main import app
            print(f"starting uvicorn on {HOST}:{PORT}")
            config = uvicorn.Config(app, host=HOST, port=PORT, log_level="warning",
                                    access_log=False)
            self.server = uvicorn.Server(config)
            self.server.run()
        except Exception as exc:               # noqa: BLE001
            # Recorded rather than raised: this is a background thread, and an
            # exception here would vanish with no console to print to. The full
            # traceback goes to the log; the message box gets the short form,
            # because a wall of stack frames helps nobody read it.
            import traceback
            self.error = f"{type(exc).__name__}: {exc}"
            print("SERVER FAILED TO START")
            traceback.print_exc()

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True


def main() -> int:
    redirect_output()          # FIRST. Everything below may need to log.

    if already_running():
        message(TITLE,
                f"{TITLE} is already running.\n\n"
                "Look for the icon in the system tray, next to the clock. "
                f"Click it and choose Open {TITLE}.")
        return 0

    if port_busy():
        message(TITLE,
                f"Something is already using port {PORT} on this machine, so "
                f"{TITLE} cannot start.\n\nIf you have just closed it, wait "
                f"a few seconds and try again.", error=True)
        return 1

    # The desktop pets' key: random, made fresh at every start, known only to this
    # process and the overlay it starts. The overlay shows it to the app as proof it
    # is the overlay; nobody else has it, so nobody else can read the pet feed.
    import secrets
    os.environ["PARAIQ_OVERLAY_TOKEN"] = secrets.token_urlsafe(32)

    srv = Server()
    threading.Thread(target=srv.run, name="uvicorn", daemon=True).start()

    # Wait for the port to answer rather than sleeping a fixed time. On a slow
    # machine a fixed wait opens the browser too early and shows a connection
    # error; on a fast one it wastes a second every launch.
    for _ in range(120):                       # up to ~30 seconds
        if srv.error:
            message(f"{TITLE} could not start",
                    f"{srv.error}\n\nFull details:\n{LOG_FILE}", error=True)
            return 1
        if port_busy():
            break
        time.sleep(0.25)
    else:
        message(f"{TITLE} could not start",
                f"The server did not respond within 30 seconds.\n\n"
                f"Full details:\n{LOG_FILE}", error=True)
        return 1

    print("server is up")

    url = open_url()
    # The updater restarts the app after an update, in the background, with
    # --background: nobody asked for a browser window, so none is opened. The
    # tray icon and the server are exactly as normal.
    if "--background" not in sys.argv:
        webbrowser.open(url)

    # THE DESKTOP PETS. Started beside the app as a separate process, and only on
    # Windows. Wrapped so that whatever goes wrong here can never stop the app.
    pets = None
    if os.name == "nt":
        try:
            from app.overlay import supervisor as _sup
            from app.services import pets_prefs as _prefs
            pets = _sup.Supervisor(lambda: _prefs.load()["enabled"], _sup.spawn_real(PORT, BACKEND))
            pets.start_thread()
        except Exception as _exc:              # noqa: BLE001
            print(f"desktop pets could not be started: {_exc}")
            pets = None

    try:
        import pystray
        from PIL import Image
    except Exception:                          # noqa: BLE001
        # No tray available: keep serving rather than exiting. A running app
        # with an awkward way to stop it beats no app at all.
        message(TITLE,
                f"{TITLE} is running at http://localhost:{PORT}\n\nThe tray icon could not "
                f"be created. To stop it, end 'pythonw.exe' in Task Manager.")
        while True:
            time.sleep(3600)

    icon_path = HERE / "assets" / "paraplanner.ico"
    image = Image.open(icon_path) if icon_path.is_file() else Image.new(
        "RGBA", (64, 64), (11, 11, 13, 255))

    def on_open(icon, item):
        webbrowser.open(url)

    def on_copy(icon, item):
        copy_to_clipboard(lan_url())
        icon.notify(f"{lan_url()} copied — colleagues can use this address",
                    TITLE)

    def pets_on(item=None) -> bool:
        try:
            from app.services import pets_prefs
            return bool(pets_prefs.load()["enabled"])
        except Exception:                      # noqa: BLE001
            return False

    def on_pets(icon, item):
        # The same switch as Settings -> Pets. The supervisor sees it within seconds.
        try:
            from app.services import pets_prefs
            pets_prefs.save({"enabled": not pets_on()})
        except Exception as exc:               # noqa: BLE001
            print(f"could not change the pets setting: {exc}")

    def on_quit(icon, item):
        icon.visible = False
        if pets is not None:
            pets.stop()
        srv.stop()
        icon.stop()

    icon = pystray.Icon(
        "paraiq-" + CHANNEL.channel, image, TITLE,
        menu=pystray.Menu(
            pystray.MenuItem(f"Open {TITLE}", on_open, default=True),
            pystray.MenuItem("Copy address for colleagues", on_copy),
            *([pystray.MenuItem("Show pets on the desktop", on_pets, checked=pets_on)]
              if os.name == "nt" else []),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(f"Stop {TITLE}", on_quit),
        ))
    icon.run()                                 # blocks until Stop is chosen

    # Give uvicorn a moment to release the port, so an immediate restart from
    # the shortcut does not hit "port busy" and look like a fault.
    time.sleep(1.5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
