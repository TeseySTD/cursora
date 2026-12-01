"""Application settings, loaded from environment variables (see .env.example)."""

from functools import lru_cache
from ipaddress import ip_address, ip_network
from typing import Annotated, Literal, Self

from fastapi import Depends, Request
from pydantic import PositiveInt, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _split_hosts(value: str) -> list[str]:
    """The non-empty entries of a comma-separated host list, as uvicorn splits it."""
    return [entry for entry in (item.strip() for item in value.split(",")) if entry]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CURSORA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    # 127.0.0.1, not localhost: on Windows/Docker Desktop "localhost" may resolve to ::1 and hang.
    database_url: str = "postgresql+asyncpg://cursora:cursora@127.0.0.1:5432/cursora"
    db_echo: bool = False
    db_connect_timeout_s: float = 5.0

    # Widget sessions (sessions module). The cookie is always HttpOnly: the widget never reads it.
    # TODO(team): default session lifetime (open question in CAPTHCA-16).
    session_ttl_s: PositiveInt = 1800
    # TODO(team): cookie flags for embedding on customer domains (open question in CAPTHCA-16).
    # Browsers accept Secure cookies from http://localhost, so the default also works in dev.
    session_cookie_secure: bool = True
    session_cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    # Signal ingestion (sessions module). The widget sends a batch every 2 s or at 100 signals,
    # so about one a second at most.
    # TODO(team): maximum batch size and rate are placeholders (open questions in CAPTHCA-17).
    signal_batch_max_bytes: PositiveInt = 32768
    signal_batch_max_signals: PositiveInt = 200
    signal_rate_max_batches: PositiveInt = 10
    signal_rate_window_s: PositiveInt = 10

    # The trained random forest and its rf.json (MVP decisions D12). Relative to the working
    # directory (the repo root locally); the image sets /app/ml/models/rf.joblib. A missing or
    # unusable model leaves the API on rules only.
    ml_model_path: str = "ml/models/rf.joblib"

    # Key of the HMAC under which the client IP is stored (MVP decisions D10): the address itself
    # is never kept on the session. The default is for local development only; set a long random
    # value anywhere else. TODO(team): key management and rotation (OQ-20).
    hmac_secret: SecretStr = SecretStr("dev-only-insecure-hmac-secret")

    # Proxies allowed to report the client IP in X-Forwarded-For: comma-separated IPs or CIDR
    # networks. Empty trusts no proxy, so the client IP is the TCP peer. Only the proxy directly in
    # front of the API belongs here: any address listed can make the API see any client IP.
    trusted_proxies: str = ""

    @field_validator("trusted_proxies")
    @classmethod
    def _trusted_proxies_are_ip_addresses(cls, value: str) -> str:
        for entry in _split_hosts(value):
            # uvicorn's "*" trusts every peer, which lets any client forge its IP (CAPTHCA-47).
            if entry == "*":
                raise ValueError("trusted_proxies must not be '*': list the proxy addresses")
            # uvicorn keeps entries it cannot parse as literal host names that never match an
            # IP peer, so a typo would silently trust nothing. Parsed the way uvicorn parses
            # them: a network with host bits set (10.0.0.1/24) is not a network to it either.
            try:
                if "/" in entry:
                    ip_network(entry)
                else:
                    ip_address(entry)
            except ValueError:
                raise ValueError(
                    f"trusted_proxies entry {entry!r} is not an IP address or network"
                ) from None
        return value

    @property
    def trusted_proxy_hosts(self) -> list[str]:
        """``trusted_proxies`` as a list, for uvicorn's ``ProxyHeadersMiddleware``."""
        return _split_hosts(self.trusted_proxies)

    @model_validator(mode="after")
    def _samesite_none_requires_secure(self) -> Self:
        # Browsers drop SameSite=None cookies without Secure: every load would be a new session.
        if self.session_cookie_samesite == "none" and not self.session_cookie_secure:
            raise ValueError("session_cookie_samesite='none' requires session_cookie_secure=true")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def get_app_settings(request: Request) -> Settings:
    """FastAPI dependency: the settings the app was created with (see ``create_app``)."""
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
