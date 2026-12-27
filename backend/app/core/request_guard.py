"""
Refuses oversized or unstorable requests before anything else reads them, and keeps
answers out of caches.
"""

import json
from urllib.parse import unquote_to_bytes

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from app.core.config import settings

MAX_BODY_BYTES = 64 * 1024
BAD_CHARACTERS = "Text can't contain null or unpaired surrogate characters."


def _has_bad_text(body: bytes) -> bool:
    """Whether a JSON body holds text the database can't store."""
    # Parsing everything twice is wasteful, and these can only arrive in these forms
    if b"\x00" not in body and b"\\u0000" not in body and b"\\ud" not in body.lower():
        return False
    try:
        pending = [json.loads(body)]
    except (ValueError, RecursionError):
        return False  # Not JSON, so the endpoint rejects it itself
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            if "\x00" in value or any("\ud800" <= c <= "\udfff" for c in value):
                return True
        elif isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    return False


class RequestGuard:
    """
    Caps request bodies, counting the bytes as they arrive because Content-Length may
    be missing, and turns away NUL characters, which the database can't take.
    """

    def __init__(self, app):
        self.app = app
        # These two have their own, larger limit
        self.unlimited = {
            f"{settings.API_V1_STR}/{path}"
            for path in ("activities/gpx", "routes/plan")
        }

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def refuse(status: int, detail: str):
            await JSONResponse({"detail": detail}, status)(scope, receive, send)

        query = unquote_to_bytes(scope.get("query_string", b""))
        if "\x00" in scope["path"] or b"\x00" in query:
            return await refuse(422, BAD_CHARACTERS)
        path = scope["path"]
        is_photo = path.startswith(f"{settings.API_V1_STR}/activities/") and (
            path.endswith("/photos")
        )
        is_avatar = path == f"{settings.API_V1_STR}/me/avatar"
        if path in self.unlimited or is_photo or is_avatar:
            return await self.app(scope, receive, send)

        too_large = "That request is too large."
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            return await refuse(413, too_large)

        body, more = bytearray(), True
        while more:
            message = await receive()
            if message["type"] != "http.request":  # The client left
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > MAX_BODY_BYTES:
                return await refuse(413, too_large)
        if _has_bad_text(bytes(body)):
            return await refuse(422, BAD_CHARACTERS)

        replayed = False

        async def replay():
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)


class NoStore:
    """
    Tells browsers and proxies not to keep API answers, which can hold personal data.
    An answer that says otherwise itself is left as it is.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(
            f"{settings.API_V1_STR}/"
        ):
            return await self.app(scope, receive, send)

        async def send_unstored(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).setdefault("Cache-Control", "no-store")
            await send(message)

        await self.app(scope, receive, send_unstored)
