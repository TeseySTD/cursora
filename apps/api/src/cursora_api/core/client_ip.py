"""The IP address of the client behind a request, and the forms in which it is stored."""

import hashlib
import hmac
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network

from fastapi import Request

# The prefix kept instead of the full address wherever a record outlives the session (BR-44).
IPV4_PREFIX_LENGTH = 24
IPV6_PREFIX_LENGTH = 48


def client_ip(request: Request) -> IPv4Address | IPv6Address | None:
    """The client IP of ``request``, or None when the peer is not an IP address.

    The value is already trustworthy here: ``create_app`` takes it from X-Forwarded-For only when
    the TCP peer is a trusted proxy (CAPTHCA-47). Routers call this and hand the address to their
    services, which never see the ``Request``. None covers a missing peer, a Unix socket and the
    test client's ``testclient`` host.
    """
    if request.client is None:
        return None
    try:
        return ip_address(request.client.host)
    except ValueError:
        return None


def network_prefix(ip: IPv4Address | IPv6Address) -> IPv4Network | IPv6Network:
    """The network of ``ip`` that is stored instead of it: /24 for IPv4, /48 for IPv6 (BR-44)."""
    length = IPV4_PREFIX_LENGTH if ip.version == 4 else IPV6_PREFIX_LENGTH
    return ip_network(f"{ip}/{length}", strict=False)


def hash_ip(ip: IPv4Address | IPv6Address, key: str) -> str:
    """Hex HMAC-SHA256 of ``ip`` under ``key``: how sessions keep the client IP (D10).

    A pseudonym, not anonymisation: whoever holds the key can test candidate addresses.
    """
    return hmac.new(key.encode(), ip.packed, hashlib.sha256).hexdigest()
