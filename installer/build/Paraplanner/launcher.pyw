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
BACKEND = HERE / 'backend'
sys.path.insert(0, str(BACKEND))
try:
    from app import channel as _channel
    CHANNEL = _channel.current()
except Exception as _exc:
    ctypes.windll.user32.MessageBoxW(None, f'ParaIQ cannot tell whether it is the live app or the demo app, so it will not start.\n\n{_exc}', 'ParaIQ', 16)
    sys.exit(1)
PORT = CHANNEL.port
TITLE = CHANNEL.app_name
HOST = '0.0.0.0'
LOG_DIR = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / CHANNEL.log_dir
LOG_FILE = LOG_DIR / 'launcher.log'

def redirect_output() -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        try:
            if LOG_FILE.exists():
                os.replace(LOG_FILE, LOG_DIR / 'launcher.prev.log')
        except OSError:
            pass
        stream = open(LOG_FILE, 'w', encoding='utf-8', buffering=1)
        sys.stdout = stream
        sys.stderr = stream
        print(f"{TITLE} launcher — {time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f'app folder: {HERE}')
    except Exception:
        import io
        sys.stdout = sys.stderr = io.StringIO()

def open_url() -> str:
    token = str(int(time.time()))
    try:
        import json
        info = json.loads((HERE / 'frontend' / 'dist' / 'build.json').read_text(encoding='utf-8'))
        token = str(info.get('ui_build') or token)
    except Exception:
        pass
    from urllib.parse import quote
    return f'http://localhost:{PORT}/?ui={quote(token)}'

def message(title: str, body: str, error: bool=False) -> None:
    flags = 16 if error else 64
    ctypes.windll.user32.MessageBoxW(None, body, title, flags)

def already_running() -> bool:
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, 'Global\\' + CHANNEL.mutex)
    return kernel32.GetLastError() == 183

def port_busy() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(('127.0.0.1', PORT)) == 0

def lan_url() -> str:
    name = socket.gethostname()
    try:
        socket.gethostbyname(name)
        return f'http://{name}:{PORT}'
    except Exception:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(('8.8.8.8', 80))
                return f'http://{s.getsockname()[0]}:{PORT}'
        except Exception:
            return f'http://localhost:{PORT}'

def copy_to_clipboard(text: str) -> None:
    try:
        import subprocess
        subprocess.run('clip', input=text.encode('utf-16le'), check=False, creationflags=134217728)
    except Exception:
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
            print(f'starting uvicorn on {HOST}:{PORT}')
            config = uvicorn.Config(app, host=HOST, port=PORT, log_level='warning', access_log=False)
            self.server = uvicorn.Server(config)
            self.server.run()
        except Exception as exc:
            import traceback
            self.error = f'{type(exc).__name__}: {exc}'
            print('SERVER FAILED TO START')
            traceback.print_exc()

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True

def main() -> int:
    redirect_output()
    if already_running():
        message(TITLE, f'{TITLE} is already running.\n\nLook for the icon in the system tray, next to the clock. Click it and choose Open {TITLE}.')
        return 0
    if port_busy():
        message(TITLE, f'Something is already using port {PORT} on this machine, so {TITLE} cannot start.\n\nIf you have just closed it, wait a few seconds and try again.', error=True)
        return 1
    import secrets
    os.environ['PARAIQ_OVERLAY_TOKEN'] = secrets.token_urlsafe(32)
    srv = Server()
    threading.Thread(target=srv.run, name='uvicorn', daemon=True).start()
    for _ in range(120):
        if srv.error:
            message(f'{TITLE} could not start', f'{srv.error}\n\nFull details:\n{LOG_FILE}', error=True)
            return 1
        if port_busy():
            break
        time.sleep(0.25)
    else:
        message(f'{TITLE} could not start', f'The server did not respond within 30 seconds.\n\nFull details:\n{LOG_FILE}', error=True)
        return 1
    print('server is up')
    url = open_url()
    webbrowser.open(url)
    pets = None
    if os.name == 'nt':
        try:
            from app.overlay import supervisor as _sup
            from app.services import pets_prefs as _prefs
            pets = _sup.Supervisor(lambda: _prefs.load()['enabled'], _sup.spawn_real(PORT, BACKEND))
            pets.start_thread()
        except Exception as _exc:
            print(f'desktop pets could not be started: {_exc}')
            pets = None
    try:
        import pystray
        from PIL import Image
    except Exception:
        message(TITLE, f"{TITLE} is running at http://localhost:{PORT}\n\nThe tray icon could not be created. To stop it, end 'pythonw.exe' in Task Manager.")
        while True:
            time.sleep(3600)
    icon_path = HERE / 'assets' / 'paraplanner.ico'
    image = Image.open(icon_path) if icon_path.is_file() else Image.new('RGBA', (64, 64), (11, 11, 13, 255))

    def on_open(icon, item):
        webbrowser.open(url)

    def on_copy(icon, item):
        copy_to_clipboard(lan_url())
        icon.notify(f'{lan_url()} copied — colleagues can use this address', TITLE)

    def pets_on(item=None) -> bool:
        try:
            from app.services import pets_prefs
            return bool(pets_prefs.load()['enabled'])
        except Exception:
            return False

    def on_pets(icon, item):
        try:
            from app.services import pets_prefs
            pets_prefs.save({'enabled': not pets_on()})
        except Exception as exc:
            print(f'could not change the pets setting: {exc}')

    def on_quit(icon, item):
        icon.visible = False
        if pets is not None:
            pets.stop()
        srv.stop()
        icon.stop()
    icon = pystray.Icon('paraiq-' + CHANNEL.channel, image, TITLE, menu=pystray.Menu(pystray.MenuItem(f'Open {TITLE}', on_open, default=True), pystray.MenuItem('Copy address for colleagues', on_copy), *([pystray.MenuItem('Show pets on the desktop', on_pets, checked=pets_on)] if os.name == 'nt' else []), pystray.Menu.SEPARATOR, pystray.MenuItem(f'Stop {TITLE}', on_quit)))
    icon.run()
    time.sleep(1.5)
    return 0
if __name__ == '__main__':
    sys.exit(main())
