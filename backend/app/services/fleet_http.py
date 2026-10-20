"""
The HTTP side of fleet monitoring: a plain ASGI middleware.

PLAIN ASGI, NOT @app.middleware("http"). The extraction and review endpoints
stream their progress to the browser; Starlette's BaseHTTPMiddleware wraps the
response body and has a history of interfering with streaming and with client
disconnects. This wrapper touches the response only to read the status code, so
a stream passes through exactly as before.

IT DOES TWO THINGS
  * notes which screen build each browser says it is running (the
    X-ParaIQ-UI header the new screens send; its absence from a real browser
    means a screen older than 0.7.14);
  * records server faults — an exception that escaped a route, or a 5xx — as an
    error fingerprint with the route (ids removed) and the exception CLASS. The
    message goes through scrub.py first. A request body is never read here.
"""
from __future__ import annotations

from app.services import fleet, scrub

# Not faults of ours: the browser went away, or a task was cancelled.
_IGNORED = {"ClientDisconnect", "EndOfStream", "BrokenResourceError",
            "ClosedResourceError", "CancelledError", "ConnectionResetError",
            "BrokenPipeError"}

_NOT_TRACKED = ("/api/client-error",)

# A request WITHOUT the build header is evidence of an old screen only when it
# is one the new screens always make through the header-adding client. Streams
# (EventSource), downloads and preview links cannot carry a custom header, so
# counting those would label every up-to-date browser "legacy".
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
                _report(scope, f"HTTP{status['code']}", "")


def _where(scope) -> str:
    route = scope.get("route")
    template = getattr(route, "path", None)
    label = template or scrub.route_label(scope.get("path", ""))
    return f"{scope.get('method', 'GET')} {label}"[:120]


def _report(scope, cls: str, message: str) -> None:
    try:
        if cls in _IGNORED:
            return
        if not str(scope.get("path", "")).startswith("/api/"):
            return
        fleet.record_error("server", _where(scope), cls, message)
    except Exception:                                          # noqa: BLE001
        pass
