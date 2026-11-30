"""Where the API takes the client IP from (CAPTHCA-47)."""

from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient
from starlette.datastructures import Address

from cursora_api.core.client_ip import client_ip, hash_ip, network_prefix
from cursora_api.core.config import Settings
from cursora_api.main import create_app

NGINX = "172.30.0.10"
CLIENT = "198.51.100.7"
FORGED = "203.0.113.9"
URL = "/_test/client-ip"


def _request_from(host: str | None) -> Request:
    client = None if host is None else Address(host, 50000)
    return Request({"type": "http", "headers": [], "client": client})


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("198.51.100.7", IPv4Address("198.51.100.7")),
        ("2001:db8::7", IPv6Address("2001:db8::7")),
        (None, None),
        ("testclient", None),
    ],
    ids=["ipv4", "ipv6", "no-client", "not-an-ip"],
)
def test_client_ip_parses_the_peer(
    host: str | None, expected: IPv4Address | IPv6Address | None
) -> None:
    assert client_ip(_request_from(host)) == expected


async def _client_ip_seen(
    trusted_proxies: str, peer: str, headers: dict[str, str] | None = None
) -> IPv4Address | IPv6Address | None:
    """The client IP a route of ``create_app()`` sees for a request from ``peer``."""
    app = create_app(Settings(env="test", trusted_proxies=trusted_proxies))

    @app.get(URL)
    async def seen(request: Request) -> dict[str, str | None]:
        ip = client_ip(request)
        return {"ip": None if ip is None else str(ip)}

    transport = ASGITransport(app=app, client=(peer, 50000))
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(URL, headers=headers)
    finally:
        await app.state.engine.dispose()
    assert response.status_code == 200
    ip = response.json()["ip"]
    return None if ip is None else ip_address(ip)


async def test_forged_header_behind_the_trusted_proxy_is_ignored() -> None:
    # Nginx appends the address it saw to what the client sent ($proxy_add_x_forwarded_for).
    seen = await _client_ip_seen(NGINX, NGINX, {"X-Forwarded-For": f"{FORGED}, {CLIENT}"})

    assert seen == IPv4Address(CLIENT)


async def test_header_from_an_untrusted_peer_is_ignored() -> None:
    seen = await _client_ip_seen(NGINX, "192.0.2.10", {"X-Forwarded-For": FORGED})

    assert seen == IPv4Address("192.0.2.10")


async def test_trusted_proxy_without_the_header_is_the_client() -> None:
    seen = await _client_ip_seen(NGINX, NGINX)

    assert seen == IPv4Address(NGINX)


async def test_without_trusted_proxies_the_peer_is_the_client() -> None:
    seen = await _client_ip_seen("", NGINX, {"X-Forwarded-For": f"{FORGED}, {CLIENT}"})

    assert seen == IPv4Address(NGINX)


async def test_trusted_network_covers_a_chain_of_proxies() -> None:
    # A second trusted hop (e.g. a load balancer in front of Nginx) is skipped as well.
    seen = await _client_ip_seen(
        "172.30.0.0/24", NGINX, {"X-Forwarded-For": f"{FORGED}, {CLIENT}, 172.30.0.20"}
    )

    assert seen == IPv4Address(CLIENT)


@pytest.mark.parametrize(
    ("ip", "prefix"),
    [
        (IPv4Address("198.51.100.7"), IPv4Network("198.51.100.0/24")),
        (IPv6Address("2001:db8:1:2::7"), IPv6Network("2001:db8:1::/48")),
    ],
    ids=["ipv4-24", "ipv6-48"],
)
def test_network_prefix(ip: IPv4Address | IPv6Address, prefix: IPv4Network | IPv6Network) -> None:
    assert network_prefix(ip) == prefix


def test_hash_ip_is_a_keyed_hex_digest() -> None:
    ip = IPv4Address("198.51.100.7")

    digest = hash_ip(ip, "key-a")

    assert len(digest) == 64
    assert int(digest, 16) >= 0
    assert "198.51.100.7" not in digest
    assert hash_ip(ip, "key-a") == digest
    assert hash_ip(ip, "key-b") != digest
    assert hash_ip(IPv4Address("198.51.100.8"), "key-a") != digest
    # The same address written differently hashes the same.
    assert hash_ip(IPv6Address("2001:db8::1"), "k") == hash_ip(IPv6Address("2001:0db8::0001"), "k")
