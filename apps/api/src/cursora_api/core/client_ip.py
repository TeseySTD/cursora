"""The IP address of the client behind a request."""

from ipaddress import IPv4Address, IPv6Address, ip_address

from fastapi import Request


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
