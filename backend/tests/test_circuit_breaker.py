"""Tests for the TMDB circuit breaker in app/services/tmdb.py.

The breaker is given a fake clock, so the tests can jump 30 or 60 seconds
ahead instantly instead of really waiting.
"""

import httpx
import pytest
from tenacity import wait_none

from app.services.tmdb import (
    BREAKER_CLOSED,
    BREAKER_FAILURE_THRESHOLD,
    BREAKER_FAILURE_WINDOW_SECONDS,
    BREAKER_HALF_OPEN,
    BREAKER_OPEN,
    BREAKER_OPEN_SECONDS,
    CircuitBreaker,
    TmdbCircuitOpenError,
    TmdbClient,
    TmdbError,
    TmdbNotFoundError,
)


class FakeClock:
    """Stands in for time.monotonic. Time only moves when a test says so."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def move_forward(self, seconds):
        self.now += seconds


def record_failures(breaker, count):
    for _ in range(count):
        breaker.record_failure()


# ---------------------------------------------------------------------------
# The breaker on its own
# ---------------------------------------------------------------------------


def test_breaker_starts_closed():
    breaker = CircuitBreaker(clock=FakeClock())

    assert breaker.state == BREAKER_CLOSED
    assert breaker.allow_request()


def test_breaker_stays_closed_below_the_threshold():
    breaker = CircuitBreaker(clock=FakeClock())

    record_failures(breaker, BREAKER_FAILURE_THRESHOLD - 1)

    assert breaker.state == BREAKER_CLOSED
    assert breaker.allow_request()


def test_breaker_opens_after_too_many_failures():
    breaker = CircuitBreaker(clock=FakeClock())

    record_failures(breaker, BREAKER_FAILURE_THRESHOLD)

    assert breaker.state == BREAKER_OPEN
    assert not breaker.allow_request()


def test_old_failures_are_forgotten():
    clock = FakeClock()
    breaker = CircuitBreaker(clock=clock)

    # Four failures, then a quiet period longer than the window, then four
    # more. Eight in total, but never five within 30 seconds.
    record_failures(breaker, BREAKER_FAILURE_THRESHOLD - 1)
    clock.move_forward(BREAKER_FAILURE_WINDOW_SECONDS + 1)
    record_failures(breaker, BREAKER_FAILURE_THRESHOLD - 1)

    assert breaker.state == BREAKER_CLOSED


def test_a_success_resets_the_failure_count():
    breaker = CircuitBreaker(clock=FakeClock())

    record_failures(breaker, BREAKER_FAILURE_THRESHOLD - 1)
    breaker.record_success()
    breaker.record_failure()

    assert breaker.state == BREAKER_CLOSED


def test_breaker_stays_open_for_the_whole_open_period():
    clock = FakeClock()
    breaker = CircuitBreaker(clock=clock)
    record_failures(breaker, BREAKER_FAILURE_THRESHOLD)

    clock.move_forward(BREAKER_OPEN_SECONDS - 1)

    assert not breaker.allow_request()


def test_breaker_becomes_half_open_after_the_open_period():
    clock = FakeClock()
    breaker = CircuitBreaker(clock=clock)
    record_failures(breaker, BREAKER_FAILURE_THRESHOLD)

    clock.move_forward(BREAKER_OPEN_SECONDS)

    assert breaker.allow_request()
    assert breaker.state == BREAKER_HALF_OPEN


def test_success_while_half_open_closes_the_breaker():
    clock = FakeClock()
    breaker = CircuitBreaker(clock=clock)
    record_failures(breaker, BREAKER_FAILURE_THRESHOLD)
    clock.move_forward(BREAKER_OPEN_SECONDS)
    breaker.allow_request()

    breaker.record_success()

    assert breaker.state == BREAKER_CLOSED
    assert breaker.allow_request()


def test_one_failure_while_half_open_opens_the_breaker_again():
    clock = FakeClock()
    breaker = CircuitBreaker(clock=clock)
    record_failures(breaker, BREAKER_FAILURE_THRESHOLD)
    clock.move_forward(BREAKER_OPEN_SECONDS)
    breaker.allow_request()

    # Just one failure, not five: TMDB is clearly still down.
    breaker.record_failure()

    assert breaker.state == BREAKER_OPEN
    assert not breaker.allow_request()


# ---------------------------------------------------------------------------
# The breaker inside TmdbClient
# ---------------------------------------------------------------------------


def make_client(handler, clock):
    transport = httpx.MockTransport(handler)
    breaker = CircuitBreaker(clock=clock)
    return TmdbClient(
        api_key="test-key",
        transport=transport,
        retry_wait=wait_none(),
        circuit_breaker=breaker,
    )


async def test_client_stops_calling_tmdb_once_the_breaker_opens():
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(503)

    client = make_client(handler, FakeClock())

    for _ in range(BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(TmdbError):
            await client.get_popular()
    attempts_before_breaker_opened = len(attempts)

    with pytest.raises(TmdbCircuitOpenError):
        await client.get_popular()
    await client.close()

    # The last call was refused without sending a single request.
    assert len(attempts) == attempts_before_breaker_opened


async def test_not_found_does_not_count_as_a_failure():
    # A 404 means TMDB is working fine; it just has no such movie.
    def handler(request):
        return httpx.Response(404)

    client = make_client(handler, FakeClock())

    for _ in range(BREAKER_FAILURE_THRESHOLD + 1):
        with pytest.raises(TmdbNotFoundError):
            await client.get_movie(999999)
    await client.close()

    assert client.circuit_breaker.state == BREAKER_CLOSED


async def test_client_tries_tmdb_again_after_the_open_period():
    tmdb_is_down = True

    def handler(request):
        if tmdb_is_down:
            return httpx.Response(503)
        return httpx.Response(200, json={"results": []})

    clock = FakeClock()
    client = make_client(handler, clock)
    for _ in range(BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(TmdbError):
            await client.get_popular()

    # TMDB recovers, and a minute later we are allowed to find out.
    tmdb_is_down = False
    clock.move_forward(BREAKER_OPEN_SECONDS)
    data = await client.get_popular()
    await client.close()

    assert data == {"results": []}
    assert client.circuit_breaker.state == BREAKER_CLOSED


async def test_poster_url_is_none_while_the_breaker_is_open():
    def handler(request):
        return httpx.Response(503)

    client = make_client(handler, FakeClock())
    for _ in range(BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(TmdbError):
            await client.get_popular()

    # A missing poster must never break a page, breaker or not.
    poster_url = await client.get_poster_url(550)
    await client.close()

    assert poster_url is None
