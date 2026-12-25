"""Where sign-in may send people, and their login token, afterwards."""

from urllib.parse import urlsplit

from fastapi import HTTPException

from app.core.config import settings

DEFAULT_PORTS = {"http": 80, "https": 443}


def is_allowed_redirect(target: str) -> bool:
    """Whether a login token may be sent to `target` (see ALLOWED_REDIRECT_ORIGINS)."""
    # Parsers disagree about these, so never accept them.
    if "\\" in target or "#" in target or any(c <= " " or c == "\x7f" for c in target):
        return False
    try:
        url = urlsplit(target)
        port = url.port or DEFAULT_PORTS.get(url.scheme)
        if "://" not in target or "@" in url.netloc:
            return False
        for entry in settings.ALLOWED_REDIRECT_ORIGINS.split(","):
            allowed = urlsplit(entry.strip())
            if not allowed.scheme or url.scheme != allowed.scheme:
                continue
            if not allowed.netloc:
                if allowed.scheme not in DEFAULT_PORTS:
                    return True
                continue
            allowed_port = allowed.port or DEFAULT_PORTS.get(allowed.scheme)
            if url.hostname == allowed.hostname and port == allowed_port:
                return True
    except ValueError:  # malformed host or port
        return False
    return False


def require_allowed_redirect(target: str) -> None:
    if not is_allowed_redirect(target):
        raise HTTPException(status_code=400, detail="redirect_uri is not allowed")
