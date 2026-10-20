"""Plain ASGI middleware: notes which screen build each browser runs, and reports server
faults (an exception that escaped a route, or a 5xx) with the route (ids removed) and the
message. A request body is never read.

Plain ASGI rather than @app.middleware("http") so streamed responses pass through
untouched.
"""
from __future__ import annotations

from app.services import fleet, scrub

_IGNORED = {"ClientDisconnect", "EndOfStream", "BrokenResourceError",
            "ClosedResourceError", "CancelledError", "ConnectionResetError",
            "BrokenPipeError"}

_NOT_TRACKED = ("/api/client-error",)

# Requests a current screen always makes through its own header-adding client; a
# request without the header from a real browser on one of these means an old screen.
_LEGACY_PROBES = ("/api/auth/state", "/api/auth/me")


class FleetMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path.startswith("/api/") and path not in _NOT_TRACKED:
            try:
                h = {k.decode("latin1").lower(): v.decode("latin1")
                     for k, v in scope.get("headers", [])
                     if k in (b"user-agent", b"x-paraiq-ui")}
                client = scope.get("client")
                if h.get("x-paraiq-ui") or path in _LEGACY_PROBES:
                    fleet.note_client(client[0] if client else "",
                                      h.get("user-agent", ""), h.get("x-paraiq-ui"))
            except Exception:                                  # noqa: BLE001
                pass

        status = {"code": 0}

        async def send_wrapper(message):
            if message.get("type") == "http.response.start":
                status["code"] = message.get("status", 0)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:                               # noqa: BLE001
            _report(scope, type(exc).__name__, str(exc))
            raise
        else:
            if status["code"] >= 500:
                _report(scope, f"HTTP {status['code']}", "", status["code"])


def _where(scope) -> str:
    route = scope.get("route")
    template = getattr(route, "path", None)
    label = template or scrub.route_label(scope.get("path", ""))
    return f"{scope.get('method', 'GET')} {label}"[:120]


def _cat(path: str) -> str:
    if "/auth/" in path:
        return "signin"
    if "/upload" in path or "/documents" in path:
        return "upload"
    if "/prepare" in path:
        return "prepare"
    return "server"


def _report(scope, cls: str, message: str, http: int = 0) -> None:
    try:
        if cls in _IGNORED:
            return
        path = str(scope.get("path", ""))
        if not path.startswith("/api/"):
            return
        text = f"{cls}: {message}" if message else cls
        fleet.problem(_cat(path), _where(scope), text, http=http or None)
    except Exception:                                          # noqa: BLE001
        pass
