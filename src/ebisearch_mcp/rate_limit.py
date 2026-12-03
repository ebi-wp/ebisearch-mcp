"""Limits how many tool calls one caller may make per minute (guidelines §9.3).

There is no login, so a caller is known only by its internet address. Each
address may make RATE_LIMIT_PER_MINUTE tool calls in any 60 seconds; the next
one gets an error saying how many seconds to wait. Addresses and networks in
RATE_LIMIT_EXEMPT (this project's own test machines) are never limited. Why the
limit is 30, and how to find a test machine's address: docs/rate-limits.md.

The addresses are kept in memory only, for a minute, and never logged
(guidelines §9.4). Each copy of the server counts on its own.
"""

import ipaddress
import time
from collections import deque
from collections.abc import Callable

from starlette.requests import Request

WINDOW_SECONDS = 60.0
# Above this many addresses, those with no calls in the last minute are
# forgotten, so the table cannot grow without end.
_PRUNE_ABOVE = 10_000

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def caller_address(request: Request | None) -> str | None:
    """The caller's internet address, or None when there is none (stdio).

    Behind EBI's front door and the Kubernetes ingress, the address the
    request comes from is the ingress's own. The ingress puts the caller's
    real address in X-Real-IP, overwriting any the caller sent, as it trusts
    the forwarded address only from EBI's internal network (its settings:
    use-forwarded-headers, set-real-ip-from 10.0.0.0/8). Run locally, without
    the ingress, the request's own address is used.
    """
    if request is None:
        return None
    forwarded = request.headers.get("x-real-ip", "").strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else None


def parse_networks(entries: list[str]) -> list[Network]:
    """The exempt addresses and networks, e.g. "10.42.28.188" or "10.42.0.0/16"."""
    return [ipaddress.ip_network(entry.strip(), strict=False) for entry in entries]


class RateLimiter:
    """Counts each address's tool calls in the last minute."""

    def __init__(
        self,
        per_minute: int,
        exempt: list[str],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.per_minute = per_minute
        self._exempt = parse_networks(exempt)
        self._clock = clock
        self._calls: dict[str, deque[float]] = {}

    def is_exempt(self, address: str) -> bool:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return False
        return any(ip in network for network in self._exempt)

    def wait_for(self, address: str | None) -> float | None:
        """Count a call from this address. None if it may go ahead; otherwise
        how many seconds until it may call again (the call is not counted)."""
        if not self.per_minute or address is None or self.is_exempt(address):
            return None
        now = self._clock()
        calls = self._calls.setdefault(address, deque())
        while calls and calls[0] <= now - WINDOW_SECONDS:
            calls.popleft()
        if len(calls) >= self.per_minute:
            return calls[0] + WINDOW_SECONDS - now
        calls.append(now)
        if len(self._calls) > _PRUNE_ABOVE:
            self._forget_idle(now)
        return None

    def _forget_idle(self, now: float) -> None:
        idle = [
            address
            for address, calls in self._calls.items()
            if not calls or calls[-1] <= now - WINDOW_SECONDS
        ]
        for address in idle:
            del self._calls[address]
