"""Refuse requests carrying a NUL character, which Postgres text cannot store."""

import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from nexctf.api.errors import api_error_response
from nexctf.exceptions import NulCharacterError

# A `\u0000` escape not itself escaped: an even run of backslashes before it.
_JSON_NUL = re.compile(rb"(?<!\\)(?:\\\\)*\\u0000")
_PERCENT_NUL = re.compile(rb"%00")


def _content_type(scope: Scope) -> bytes:
    """The request's lowercased media type, without parameters."""
    for name, value in scope["headers"]:
        if name == b"content-type":
            return value.split(b";", 1)[0].strip().lower()
    return b""


def _body_pattern(media_type: bytes) -> re.Pattern[bytes] | None:
    """How a body of *media_type* escapes a NUL, None when it cannot."""
    if media_type == b"application/x-www-form-urlencoded":
        return _PERCENT_NUL
    # FastAPI parses a body without a content type as JSON.
    if media_type in (b"", b"application/json") or media_type.endswith(b"+json"):
        return _JSON_NUL
    return None


def _has_nul(data: bytes | bytearray, pattern: re.Pattern[bytes] | None) -> bool:
    """Whether *data* holds a raw NUL or one spelled by *pattern*."""
    return b"\x00" in data or (pattern is not None and bool(pattern.search(data)))


def _target_has_nul(scope: Scope) -> bool:
    """Whether the request's path or query string carries a NUL."""
    return "\x00" in scope["path"] or _has_nul(scope["query_string"], _PERCENT_NUL)


class _Guard:
    """Buffers one request's body and refuses it once complete if it holds a NUL."""

    def __init__(self, scope: Scope, receive: Receive, send: Send) -> None:
        self.scope = scope
        self._receive = receive
        self._send = send
        self.pattern = _body_pattern(_content_type(scope))
        self.body = bytearray()
        self.found = False
        self.refused = False

    async def receive(self) -> Message:
        """Pass a message through, raising when the finished body holds a NUL."""
        message = await self._receive()
        if message["type"] == "http.request":
            self.body += message.get("body", b"")
            if not message.get("more_body") and _has_nul(self.body, self.pattern):
                self.found = True
                raise NulCharacterError()
        return message

    async def send(self, message: Message) -> None:
        """Forward the response, replaced by the refusal after a NUL."""
        if not self.found:
            await self._send(message)
        elif not self.refused:
            self.refused = True
            await api_error_response(NulCharacterError.api_error)(
                self.scope, self._receive, self._send
            )


class NulGuardMiddleware:
    """Refuse a NUL in the path, the query string or a non-multipart body.

    Multipart bodies are let through: uploaded files may hold NUL bytes.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if _target_has_nul(scope):
            await api_error_response(NulCharacterError.api_error)(scope, receive, send)
            return
        if _content_type(scope).startswith(b"multipart/"):
            await self.app(scope, receive, send)
            return
        guard = _Guard(scope, receive, send)
        await self.app(scope, guard.receive, guard.send)
