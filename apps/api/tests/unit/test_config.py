import pytest
from pydantic import ValidationError

from cursora_api.core.config import Settings


def test_samesite_none_requires_secure() -> None:
    with pytest.raises(ValidationError, match="requires session_cookie_secure"):
        Settings(env="test", session_cookie_samesite="none", session_cookie_secure=False)


def test_samesite_none_with_secure_is_allowed() -> None:
    settings = Settings(env="test", session_cookie_samesite="none", session_cookie_secure=True)
    assert settings.session_cookie_samesite == "none"


def test_no_proxy_is_trusted_by_default() -> None:
    assert Settings(env="test").trusted_proxy_hosts == []


def test_trusted_proxies_accept_addresses_and_networks() -> None:
    settings = Settings(env="test", trusted_proxies=" 172.30.0.10, 10.0.0.0/8,2001:db8::1 ,")
    assert settings.trusted_proxy_hosts == ["172.30.0.10", "10.0.0.0/8", "2001:db8::1"]


@pytest.mark.parametrize("value", ["*", "10.0.0.1, *"], ids=["alone", "in-a-list"])
def test_wildcard_proxy_is_rejected(value: str) -> None:
    with pytest.raises(ValidationError, match="must not be '\\*'"):
        Settings(env="test", trusted_proxies=value)


@pytest.mark.parametrize("entry", ["nginx", "localhost", "300.1.2.3", "10.0.0.1/24", "10.0.0.0/33"])
def test_trusted_proxies_reject_what_is_not_an_ip(entry: str) -> None:
    # uvicorn would keep these as literals that never match an IP peer.
    with pytest.raises(ValidationError, match="not an IP address or network"):
        Settings(env="test", trusted_proxies=entry)


def test_hmac_secret_is_not_shown_in_reprs() -> None:
    settings = Settings(env="test", hmac_secret="s3cret-key")

    assert settings.hmac_secret.get_secret_value() == "s3cret-key"
    assert "s3cret-key" not in repr(settings)
