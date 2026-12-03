"""Tests for the limit on each caller's tool calls per minute."""

import pytest

from ebisearch_mcp.rate_limit import RateLimiter


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_calls_up_to_the_limit_go_ahead_then_wait_is_given() -> None:
    clock = Clock()
    limiter = RateLimiter(3, [], clock)

    assert [limiter.wait_for("192.0.2.7") for _ in range(3)] == [None, None, None]
    clock.now += 20
    assert limiter.wait_for("192.0.2.7") == pytest.approx(40)


def test_the_limit_is_for_any_60_seconds() -> None:
    clock = Clock()
    limiter = RateLimiter(2, [], clock)
    limiter.wait_for("192.0.2.7")
    clock.now += 30
    limiter.wait_for("192.0.2.7")

    clock.now += 30  # the first call is now a minute old
    assert limiter.wait_for("192.0.2.7") is None
    assert limiter.wait_for("192.0.2.7") is not None


def test_a_refused_call_does_not_count() -> None:
    clock = Clock()
    limiter = RateLimiter(1, [], clock)
    limiter.wait_for("192.0.2.7")
    for _ in range(5):
        limiter.wait_for("192.0.2.7")

    clock.now += 60
    assert limiter.wait_for("192.0.2.7") is None


def test_each_address_has_its_own_limit() -> None:
    limiter = RateLimiter(1, [], Clock())

    assert limiter.wait_for("192.0.2.7") is None
    assert limiter.wait_for("198.51.100.1") is None
    assert limiter.wait_for("192.0.2.7") is not None


@pytest.mark.parametrize("address", ["10.42.28.188", "172.22.10.48"])
def test_exempt_addresses_and_networks_are_never_limited(address: str) -> None:
    limiter = RateLimiter(1, ["10.42.0.0/16", "172.22.10.48"], Clock())

    assert [limiter.wait_for(address) for _ in range(5)] == [None] * 5


def test_zero_means_no_limit_and_no_address_means_not_counted() -> None:
    assert RateLimiter(0, [], Clock()).wait_for("192.0.2.7") is None
    limiter = RateLimiter(1, [], Clock())
    assert [limiter.wait_for(None) for _ in range(3)] == [None] * 3


def test_a_wrong_exempt_entry_stops_the_server_starting() -> None:
    with pytest.raises(ValueError):
        RateLimiter(30, ["not-an-address"], Clock())
