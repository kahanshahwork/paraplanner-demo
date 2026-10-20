"""
The Windows side of the overlay: real windows on the real screen.

*** THIS FILE HAS NOT BEEN RUN ON WINDOWS YET. ***
It was written and reviewed without a Windows machine to try it on (see the 0.7.17
changelog, "Not proven"). Everything it hands to Windows is checked by tests that
can run anywhere (the pixel format, the structures' sizes, the logic around it),
but whether a window actually appears, stays on top, drags and clicks is only
known once somebody runs it. It is built so that being wrong costs little:

  * it runs in its own process, so a crash here cannot touch the app;
  * every Windows call is wrapped, so one failing call is logged and skipped
    rather than stopping the overlay;
  * pets can be switched off from the tray menu and from Settings, which also
    stops this process.

HOW A PET IS SHOWN. A "layered" window: the picture is handed to Windows with its
own per-pixel transparency (UpdateLayeredWindow), so Orin and the monitor are
solid and everything else is see-through - and mouse clicks pass straight through
the see-through parts to whatever is underneath. The window is a tool window (no
taskbar button, not in Alt-Tab), always on top, and never takes the keyboard
focus when it is clicked.

ONE THREAD. Windows delivers a window's messages to the thread that made it, so
everything happens on the main thread: the loop in main.py calls pump() many
times a second, and clicks and drags arrive as events through drain_events().
"""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes as wt

log = logging.getLogger("paraiq.overlay")

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x8, 0x80, 0x80000, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
HWND_TOPMOST = wt.HWND(-1)
ULW_ALPHA, AC_SRC_OVER, AC_SRC_ALPHA = 2, 0, 1
BI_RGB, DIB_RGB_COLORS = 0, 0
PM_REMOVE = 1
WM_MOUSEACTIVATE, WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONUP, WM_CAPTURECHANGED, WM_NULL = \
    0x21, 0x200, 0x201, 0x202, 0x205, 0x215, 0x0
MA_NOACTIVATE = 3
MF_STRING = 0
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
IDC_ARROW = 32512
DRAG_THRESHOLD = 4          # pixels the mouse must travel before a press counts as a drag

MENU_OPEN, MENU_HIDE, MENU_OFF = 1, 2, 3


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wt.LONG), ("cy", wt.LONG)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wt.HWND), ("message", wt.UINT), ("wParam", wt.WPARAM), ("lParam", wt.LPARAM),
                ("time", wt.DWORD), ("pt", POINT)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wt.DWORD)]


MONITORENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ctypes.POINTER(RECT), wt.LPARAM)


WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def _sig(fn, restype, *argtypes):
    fn.restype = restype
    fn.argtypes = list(argtypes)


# Every signature is spelled out. Without it ctypes passes 64-bit handles as 32-bit
# integers and the call fails in ways that are hard to see.
_sig(user32.DefWindowProcW, LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_sig(user32.RegisterClassW, wt.ATOM, ctypes.POINTER(WNDCLASSW))
_sig(user32.CreateWindowExW, wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
_sig(user32.DestroyWindow, wt.BOOL, wt.HWND)
_sig(user32.ShowWindow, wt.BOOL, wt.HWND, ctypes.c_int)
_sig(user32.SetWindowPos, wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT)
_sig(user32.GetWindowRect, wt.BOOL, wt.HWND, ctypes.POINTER(RECT))
_sig(user32.GetCursorPos, wt.BOOL, ctypes.POINTER(POINT))
_sig(user32.SetCapture, wt.HWND, wt.HWND)
_sig(user32.ReleaseCapture, wt.BOOL)
_sig(user32.PeekMessageW, wt.BOOL, ctypes.POINTER(MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT)
_sig(user32.TranslateMessage, wt.BOOL, ctypes.POINTER(MSG))
_sig(user32.DispatchMessageW, LRESULT, ctypes.POINTER(MSG))
_sig(user32.LoadCursorW, wt.HANDLE, wt.HINSTANCE, wt.LPCWSTR)
_sig(user32.GetDC, wt.HDC, wt.HWND)
_sig(user32.ReleaseDC, ctypes.c_int, wt.HWND, wt.HDC)
_sig(user32.UpdateLayeredWindow, wt.BOOL, wt.HWND, wt.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE), wt.HDC,
     ctypes.POINTER(POINT), wt.COLORREF, ctypes.POINTER(BLENDFUNCTION), wt.DWORD)
_sig(user32.CreatePopupMenu, wt.HMENU)
_sig(user32.AppendMenuW, wt.BOOL, wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR)
_sig(user32.TrackPopupMenu, wt.BOOL, wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.LPVOID)
_sig(user32.DestroyMenu, wt.BOOL, wt.HMENU)
_sig(user32.SetForegroundWindow, wt.BOOL, wt.HWND)
_sig(user32.EnumWindows, wt.BOOL, WNDENUMPROC, wt.LPARAM)
_sig(user32.IsWindowVisible, wt.BOOL, wt.HWND)
_sig(user32.IsIconic, wt.BOOL, wt.HWND)
_sig(user32.GetWindowTextW, ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
_sig(user32.GetWindowTextLengthW, ctypes.c_int, wt.HWND)
_sig(user32.BringWindowToTop, wt.BOOL, wt.HWND)
_sig(user32.keybd_event, None, wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t)
_sig(user32.PostMessageW, wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_sig(user32.EnumDisplayMonitors, wt.BOOL, wt.HDC, ctypes.POINTER(RECT), MONITORENUMPROC, wt.LPARAM)
_sig(user32.GetMonitorInfoW, wt.BOOL, wt.HANDLE, ctypes.POINTER(MONITORINFO))
_sig(gdi32.CreateCompatibleDC, wt.HDC, wt.HDC)
_sig(gdi32.DeleteDC, wt.BOOL, wt.HDC)
_sig(gdi32.CreateDIBSection, wt.HBITMAP, wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT,
     ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD)
_sig(gdi32.SelectObject, wt.HANDLE, wt.HDC, wt.HANDLE)
_sig(gdi32.DeleteObject, wt.BOOL, wt.HANDLE)
_sig(gdi32.GetDeviceCaps, ctypes.c_int, wt.HDC, ctypes.c_int)
_sig(kernel32.GetModuleHandleW, wt.HMODULE, wt.LPCWSTR)
_sig(kernel32.OpenProcess, wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
_sig(kernel32.GetExitCodeProcess, wt.BOOL, wt.HANDLE, ctypes.POINTER(wt.DWORD))
_sig(kernel32.CloseHandle, wt.BOOL, wt.HANDLE)


def premultiplied_bgra(img) -> bytes:
    """A Pillow RGBA picture as the bytes Windows wants for a layered window:
    blue, green, red, alpha, with colour already multiplied by alpha."""
    return img.convert("RGBa").tobytes("raw", "BGRa")


def make_bitmap_info(w: int, h: int) -> BITMAPINFO:
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h              # negative: top row first, as Pillow stores it
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB
    bmi.bmiHeader.biSizeImage = w * h * 4
    return bmi


CLASS_NAME = "ParaIQPetWindow"


class PetWindow:
    """One pet's window."""

    def __init__(self, plat: "WinPlatform", pid: str, w: int, h: int, x: int, y: int):
        self.plat, self.pid, self.w, self.h = plat, pid, w, h
        self.hwnd = user32.CreateWindowExW(
            WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE, CLASS_NAME, "ParaIQ pet",
            WS_POPUP, x, y, w, h, None, None, plat.hinst, None)
        if not self.hwnd:
            raise OSError(f"CreateWindowExW failed ({ctypes.get_last_error()})")
        self.x, self.y = x, y
        self.drag = None
        self._screen_dc = user32.GetDC(None)
        self._mem_dc = gdi32.CreateCompatibleDC(self._screen_dc)
        bits = ctypes.c_void_p()
        self._bmp = gdi32.CreateDIBSection(self._screen_dc, ctypes.byref(make_bitmap_info(w, h)), DIB_RGB_COLORS,
                                           ctypes.byref(bits), None, 0)
        if not self._bmp or not bits.value:
            raise OSError("CreateDIBSection failed")
        self._bits = bits.value
        self._old = gdi32.SelectObject(self._mem_dc, self._bmp)
        plat.by_hwnd[self.hwnd] = self
        self._first = True

    # ---- drawing
    def set_image(self, img) -> None:
        if img.size != (self.w, self.h):
            return                                             # a stale frame from before a resize
        raw = premultiplied_bgra(img)
        ctypes.memmove(self._bits, raw, len(raw))
        pos, size, src = POINT(self.x, self.y), SIZE(self.w, self.h), POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        ok = user32.UpdateLayeredWindow(self.hwnd, self._screen_dc, ctypes.byref(pos), ctypes.byref(size),
                                        self._mem_dc, ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA)
        if not ok:
            log.warning("UpdateLayeredWindow failed (%s)", ctypes.get_last_error())
        if self._first:
            self._first = False
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)

    def show(self, on: bool) -> None:
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if on else SW_HIDE)

    def raise_to_top(self) -> None:
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def destroy(self) -> None:
        self.plat.by_hwnd.pop(self.hwnd, None)
        try:
            user32.DestroyWindow(self.hwnd)
        finally:
            gdi32.SelectObject(self._mem_dc, self._old)
            gdi32.DeleteObject(self._bmp)
            gdi32.DeleteDC(self._mem_dc)
            user32.ReleaseDC(None, self._screen_dc)

    # ---- the mouse
    def on_message(self, msg: int, wparam: int, lparam: int):
        """Returns a value to hand back to Windows, or None to let the default handle it."""
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE                               # clicking a pet never steals focus
        if msg == WM_LBUTTONDOWN:
            cur = POINT()
            user32.GetCursorPos(ctypes.byref(cur))
            self.drag = {"cx": cur.x, "cy": cur.y, "x": self.x, "y": self.y, "moved": False}
            user32.SetCapture(self.hwnd)
            return 0
        if msg == WM_MOUSEMOVE and self.drag:
            cur = POINT()
            user32.GetCursorPos(ctypes.byref(cur))
            dx, dy = cur.x - self.drag["cx"], cur.y - self.drag["cy"]
            if abs(dx) + abs(dy) >= DRAG_THRESHOLD:
                self.drag["moved"] = True
            if self.drag["moved"]:
                self.x, self.y = self.drag["x"] + dx, self.drag["y"] + dy
                user32.SetWindowPos(self.hwnd, HWND_TOPMOST, self.x, self.y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)
            return 0
        if msg == WM_LBUTTONUP and self.drag:
            moved = self.drag["moved"]
            self.drag = None
            user32.ReleaseCapture()
            # keep the whole pet on a screen, then report where it ended up
            if moved:
                self.x, self.y = self.plat.keep_on_screen(self.x, self.y, self.w, self.h)
                user32.SetWindowPos(self.hwnd, HWND_TOPMOST, self.x, self.y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)
                self.plat.events.append(("moved", self.pid, self.x, self.y))
            else:
                self.plat.events.append(("click", self.pid))
            return 0
        if msg == WM_CAPTURECHANGED:
            self.drag = None
            return 0
        if msg == WM_RBUTTONUP:
            self.menu()
            return 0
        return None

    def menu(self) -> None:
        cur = POINT()
        user32.GetCursorPos(ctypes.byref(cur))
        hmenu = user32.CreatePopupMenu()
        try:
            user32.AppendMenuW(hmenu, MF_STRING, MENU_OPEN, "Open this case")
            user32.AppendMenuW(hmenu, MF_STRING, MENU_HIDE, "Hide this pet")
            user32.AppendMenuW(hmenu, MF_STRING, MENU_OFF, "Turn pets off")
            user32.SetForegroundWindow(self.hwnd)              # or the menu will not close when clicked away
            cmd = user32.TrackPopupMenu(hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, cur.x, cur.y, 0,
                                        self.hwnd, None)
            user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        finally:
            user32.DestroyMenu(hmenu)
        if cmd == MENU_OPEN:
            self.plat.events.append(("click", self.pid))
        elif cmd == MENU_HIDE:
            self.plat.events.append(("dismiss", self.pid))
        elif cmd == MENU_OFF:
            self.plat.events.append(("off", self.pid))


class WinPlatform:
    def __init__(self):
        self._make_dpi_aware()
        self.hinst = kernel32.GetModuleHandleW(None)
        self.events: list[tuple] = []
        self.by_hwnd: dict = {}
        self._areas: list[tuple] = []
        self._areas_at = 0.0
        self._wndproc = WNDPROC(self._proc)                    # kept alive on self: Windows holds only a pointer
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = self.hinst
        wc.hCursor = user32.LoadCursorW(None, ctypes.cast(IDC_ARROW, wt.LPCWSTR))
        wc.lpszClassName = CLASS_NAME
        if not user32.RegisterClassW(ctypes.byref(wc)):
            raise OSError(f"RegisterClassW failed ({ctypes.get_last_error()})")

    @staticmethod
    def _make_dpi_aware() -> None:
        """Work in real pixels, so a pet is not blurred by Windows stretching it."""
        for attempt in (lambda: ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)),
                        lambda: ctypes.windll.shcore.SetProcessDpiAwareness(2),
                        lambda: ctypes.windll.user32.SetProcessDPIAware()):
            try:
                attempt()
                return
            except Exception:                                  # noqa: BLE001
                continue

    def _proc(self, hwnd, msg, wparam, lparam):
        try:
            win = self.by_hwnd.get(hwnd)
            if win is not None:
                res = win.on_message(msg, wparam, lparam)
                if res is not None:
                    return res
        except Exception:                                      # noqa: BLE001
            log.exception("error handling a window message")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ---- the interface main.py uses
    def pump(self) -> None:
        msg = MSG()
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def raise_app_window(self, matches) -> bool:
        """Find the visible window whose title `matches` and bring it to the front,
        restoring it if minimised. Topmost match first. False if there is none."""
        found: list = []

        def each(hwnd, _):
            try:
                if user32.IsWindowVisible(hwnd):
                    n = user32.GetWindowTextLengthW(hwnd)
                    if n:
                        buf = ctypes.create_unicode_buffer(n + 1)
                        user32.GetWindowTextW(hwnd, buf, n + 1)
                        if matches(buf.value):
                            found.append(hwnd)
            except Exception:                                  # noqa: BLE001
                pass
            return True

        user32.EnumWindows(WNDENUMPROC(each), 0)
        if not found:
            return False
        hwnd = found[0]
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        return True

    def drain_events(self) -> list[tuple]:
        ev, self.events = self.events, []
        return ev

    def create(self, pid: str, w: int, h: int, x: int, y: int) -> PetWindow:
        return PetWindow(self, pid, w, h, x, y)

    def dpi_scale(self) -> float:
        try:
            dpi = ctypes.windll.user32.GetDpiForSystem()
        except Exception:                                      # noqa: BLE001
            dc = user32.GetDC(None)
            try:
                dpi = gdi32.GetDeviceCaps(dc, 88)              # LOGPIXELSX
            finally:
                user32.ReleaseDC(None, dc)
        return max(1.0, dpi / 96.0)

    def work_areas(self) -> list[tuple]:
        """The usable part (not under the taskbar) of every screen, main screen first."""
        import time
        now = time.monotonic()
        if self._areas and now - self._areas_at < 5.0:
            return self._areas
        found: list[tuple] = []

        def cb(hmon, hdc, rect, data):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcWork
                primary = bool(mi.dwFlags & 1)
                found.append((primary, (r.left, r.top, r.right, r.bottom)))
            return True

        proc = MONITORENUMPROC(cb)
        user32.EnumDisplayMonitors(None, None, proc, 0)
        found.sort(key=lambda p: not p[0])
        self._areas = [r for _, r in found] or [(0, 0, 1280, 720)]
        self._areas_at = now
        return self._areas

    def keep_on_screen(self, x: int, y: int, w: int, h: int) -> tuple[int, int]:
        from app.overlay import model
        areas = self.work_areas()
        # a pet dropped mostly off every screen is brought back to the nearest one
        if model.on_screen((x, y, x + w, y + h), areas):
            return x, y
        return model.clamp_into(x, y, w, h, areas)

    def suppressed(self) -> bool:
        """A presentation, a full-screen program or a game is up: stay out of the way.
        (SHQueryUserNotificationState: 2 = busy, 3 = full-screen Direct3D, 4 = presentation.)"""
        state = ctypes.c_int(0)
        try:
            if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
                return False
        except Exception:                                      # noqa: BLE001
            return False
        return state.value in (2, 3, 4)

    def process_alive(self, pid: int) -> bool:
        h = kernel32.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = wt.DWORD(0)
            if not kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
                return True
            return code.value == 259                           # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(h)
