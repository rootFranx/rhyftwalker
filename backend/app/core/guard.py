"""Turns away requests a hostile web page could make, before anything reads them.

Listening on 127.0.0.1 keeps other machines out, but not the operator's own
browser, which will send requests to it for any page that asks.
"""
from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_WRITES = {"POST", "PUT", "PATCH", "DELETE"}
#: Generous for an imported interface report, the largest thing sent here.
MAX_BODY_BYTES = 10 * 1024 * 1024


def _hostname(host: str) -> str | None:
    try:
        parts = urlsplit(f"//{host}")
        _ = parts.port  # raises ValueError when it is not a port
    except ValueError:
        return None
    if parts.path or parts.query or parts.fragment or parts.username is not None:
        return None
    return parts.hostname


class RequestGuard:
    def __init__(
        self, app: ASGIApp, *, hosts: Iterable[str], origins: Iterable[str], strict_content: bool = True
    ) -> None:
        self.app = app
        self.hosts = {host.lower() for host in hosts}
        self.origins = set(origins)
        self.strict_content = strict_content

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # No WebSocket endpoint exists; closing without a reply refuses it.
        refusal = self._refusal(scope["method"], Headers(scope=scope))

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                self._protect(MutableHeaders(scope=message))
            await send(message)

        if refusal is not None:
            status, detail = refusal
            await JSONResponse({"detail": detail}, status)(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)

    def _refusal(self, method: str, headers: Headers) -> tuple[int, str] | None:
        # A page that points its own name at 127.0.0.1 (DNS rebinding) still
        # sends that name here.
        hosts = headers.getlist("host")
        if len(hosts) != 1 or _hostname(hosts[0]) not in self.hosts:
            return 421, "This server does not answer to that host name."
        origins = headers.getlist("origin")
        if origins:
            if len(origins) != 1 or origins[0] not in self.origins:
                return 403, "Requests from that web page are not accepted."
        elif headers.get("sec-fetch-site", "none") not in ("none", "same-origin"):
            # A browser says another site asked, but not which.
            return 403, "Requests from other web pages are not accepted."
        if method in _WRITES:
            length = headers.get("content-length")
            if length is None and "transfer-encoding" in headers:
                return 411, "Send the length of the body."
            if length is not None and (not length.isdigit() or int(length) > MAX_BODY_BYTES):
                return 413, "The body is too large."
            # Browsers send other types across sites without asking first.
            kind = headers.get("content-type", "").split(";")[0].strip().lower()
            if (length not in (None, "0") or kind) and kind != "application/json":
                return 415, "Send the body as application/json."
        return None

    def _protect(self, headers: MutableHeaders) -> None:
        headers["X-Content-Type-Options"] = "nosniff"
        headers["X-Frame-Options"] = "DENY"
        headers["Referrer-Policy"] = "no-referrer"
        headers["Cross-Origin-Resource-Policy"] = "same-origin"
        headers["Cache-Control"] = "no-store"
        if self.strict_content:
            headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
