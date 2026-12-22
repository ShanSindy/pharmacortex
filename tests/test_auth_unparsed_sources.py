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
