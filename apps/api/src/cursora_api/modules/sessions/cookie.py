"""The session cookie: its name, how routers read it and how they set it.

Shared by every router that may change a session's expiry, so the cookie always expires with
the session it holds.
"""

from typing import Annotated

from fastapi import Cookie, Response

from cursora_api.core.config import Settings
from cursora_api.modules.sessions.models import WidgetSession

# Holds the session id. Never log or return its value.
SESSION_COOKIE = "cursora_session"

# A route parameter that reads the session id from the cookie (None without one).
type SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]


def set_session_cookie(response: Response, session: WidgetSession, settings: Settings) -> None:
    """Put the session id in an HttpOnly cookie that expires with the session."""
    response.set_cookie(
        SESSION_COOKIE,
        session.id,
        expires=session.expires_at,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite=settings.session_cookie_samesite,
    )
