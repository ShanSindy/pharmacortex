"""A remote client cannot select the exempt shared source by anything it sends; only a non-IP TCP peer maps to it."""
import ipaddress

import pytest

from pharmacortex.api import throttle

PROXY = (ipaddress.ip_network("10.0.0.0/8"),)


@pytest.mark.parametrize("xff", ["not-an-ip", "evil, 203.0.113.9, junk", "", "::zzz", "203.0.113.9,not-an-ip", "\x00", "a" * 2000])
def test_forged_forwarded_headers_from_an_untrusted_peer_are_ignored(xff):
    assert throttle.source_of("198.51.100.7", xff, PROXY) == "198.51.100.7"


@pytest.mark.parametrize("xff", ["not-an-ip", "junk, junk", "", "::zzz", "\x00"])
def test_garbage_forwarded_values_never_make_a_parseable_peer_unparsed(xff):
    assert throttle.source_of("10.1.2.3", xff, PROXY) != throttle.UNPARSED


def test_only_a_non_ip_peer_maps_to_the_shared_source():
    for peer in (None, "", "testclient", "unix"):
        assert throttle.source_of(peer, "203.0.113.9", PROXY) == throttle.UNPARSED
    assert throttle.source_of("10.1.2.3", "203.0.113.9", PROXY) == "203.0.113.9"


def _client_after_uvicorn(peer, xff, allow="127.0.0.1"):
    """What the application sees as the client after uvicorn's own proxy-header handling (the real middleware, as used by `--proxy-headers`)."""
    import asyncio

    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    seen = {}

    async def app(scope, receive, send):
        seen["client"] = scope.get("client")
    scope = {"type": "http", "client": (peer, 5000), "headers": [(b"x-forwarded-for", xff.encode())]}
    asyncio.run(ProxyHeadersMiddleware(app, trusted_hosts=allow)(scope, None, None))
    return seen["client"][0]


@pytest.mark.parametrize("xff", ["not-an-ip", "junk, junk", "203.0.113.9, junk"])
def test_a_remote_peer_cannot_make_uvicorn_report_a_non_ip_client(xff):
    """Only the trusted peer (127.0.0.1 in the container image) can; a remote peer's forwarded header is ignored by uvicorn before the application sees it."""
    assert throttle.source_of(_client_after_uvicorn("203.0.113.5", xff), None, PROXY) == "203.0.113.5"


def test_only_a_local_trusted_peer_can_produce_a_non_ip_client_through_uvicorn():
    host = _client_after_uvicorn("127.0.0.1", "not-an-ip")
    assert host == "not-an-ip" and throttle.source_of(host, None, PROXY) == throttle.UNPARSED       # a process on the same host, not a remote client
