"""Tests for TmdbRateLimiter, the Redis token bucket in app/services/tmdb.py.

The bucket runs as a Lua script inside the fake Redis from conftest.py.
Time is controlled by a FakeClock instead of the real clock, so a test
can move time forward by a whole second without actually waiting.

Most tests use a small bucket (3 tokens, 1 new token per second), so the
numbers are easy to follow.
"""

import httpx
import pytest
from fakeredis import FakeAsyncRedis
from tenacity import wait_none

from app.services.tmdb import (
    BREAKER_CLOSED,
    RATE_LIMIT_KEY,
    TmdbClient,
    TmdbRateLimitedError,
    TmdbRateLimiter,
)

SMALL_BURST = 3
ONE_PER_SECOND = 1


class FakeClock:
    """A clock that only moves when a test (or FakeSleep) moves it."""

    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now

    def move_forward(self, seconds):
        self.now = self.now + seconds


class FakeSleep:
    """Stands in for asyncio.sleep: writes down each wait and moves the clock instead."""

    def __init__(self, clock):
        self.clock = clock
        self.waits = []

    async def __call__(self, seconds):
        self.waits.append(seconds)
        self.clock.move_forward(seconds)


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def fake_sleep(clock):
    return FakeSleep(clock)


def make_limiter(fake_redis, clock, fake_sleep, max_wait_seconds=10):
    return TmdbRateLimiter(
        fake_redis,
        requests_per_second=ONE_PER_SECOND,
        burst=SMALL_BURST,
        max_wait_seconds=max_wait_seconds,
        clock=clock,
        sleep=fake_sleep,
    )


async def take_tokens(limiter, how_many):
    """Ask for tokens how_many times and return each answer (0 means "got one")."""
    answers = []
    for _ in range(how_many):
        answers.append(await limiter.try_to_take_token())
    return answers


async def test_a_full_bucket_allows_a_burst_then_says_wait(fake_redis, clock, fake_sleep):
    limiter = make_limiter(fake_redis, clock, fake_sleep)

    answers = await take_tokens(limiter, 4)

    # Three tokens, then the fourth request has to wait one second for
    # the next token to arrive.
    assert answers == [0, 0, 0, 1.0]


async def test_tokens_come_back_over_time(fake_redis, clock, fake_sleep):
    limiter = make_limiter(fake_redis, clock, fake_sleep)
    await take_tokens(limiter, 3)

    clock.move_forward(2)
    answers = await take_tokens(limiter, 3)

    # Two seconds bring back two tokens, not more.
    assert answers == [0, 0, 1.0]


async def test_bucket_never_holds_more_than_the_burst(fake_redis, clock, fake_sleep):
    limiter = make_limiter(fake_redis, clock, fake_sleep)
    await take_tokens(limiter, 3)

    # A long quiet time must not save up 100 tokens for one huge burst.
    clock.move_forward(100)
    answers = await take_tokens(limiter, 4)

    assert answers == [0, 0, 0, 1.0]


async def test_all_processes_share_one_bucket(fake_redis_server, clock, fake_sleep):
    # Two limiters with their own Redis connections, like two API processes.
    first_process = make_limiter(FakeAsyncRedis(server=fake_redis_server), clock, fake_sleep)
    second_process = make_limiter(FakeAsyncRedis(server=fake_redis_server), clock, fake_sleep)

    await take_tokens(first_process, 2)
    answers = await take_tokens(second_process, 2)

    # Together they only get the three tokens one bucket holds.
    assert answers == [0, 1.0]


async def test_wait_for_turn_waits_for_the_next_token(fake_redis, clock, fake_sleep):
    limiter = make_limiter(fake_redis, clock, fake_sleep)
    await take_tokens(limiter, 3)

    await limiter.wait_for_turn()

    assert fake_sleep.waits == [1.0]


async def test_wait_for_turn_gives_up_instead_of_waiting_too_long(fake_redis, clock, fake_sleep):
    limiter = make_limiter(fake_redis, clock, fake_sleep, max_wait_seconds=0.5)
    await take_tokens(limiter, 3)

    with pytest.raises(TmdbRateLimitedError):
        await limiter.wait_for_turn()

    # It gave up straight away instead of sleeping first.
    assert fake_sleep.waits == []


async def test_requests_go_through_when_redis_is_down(
    fake_redis, fake_redis_server, clock, fake_sleep
):
    limiter = make_limiter(fake_redis, clock, fake_sleep)
    fake_redis_server.connected = False

    answers = await take_tokens(limiter, 5)

    # The limiter must never be the reason the app stops working.
    assert answers == [0, 0, 0, 0, 0]


async def test_bucket_key_expires_when_unused(fake_redis, clock, fake_sleep):
    limiter = make_limiter(fake_redis, clock, fake_sleep)

    await take_tokens(limiter, 1)

    seconds_left = await fake_redis.ttl(RATE_LIMIT_KEY)
    assert 0 < seconds_left <= 60


# --- The limiter inside TmdbClient ---------------------------------------------


def make_client(handler, limiter):
    transport = httpx.MockTransport(handler)
    return TmdbClient(
        api_key="test-key",
        transport=transport,
        retry_wait=wait_none(),
        rate_limiter=limiter,
    )


async def test_client_does_not_call_tmdb_when_rate_limited(fake_redis, clock, fake_sleep):
    limiter = make_limiter(fake_redis, clock, fake_sleep, max_wait_seconds=0)
    await take_tokens(limiter, 3)
    sent_requests = []

    def handler(request):
        sent_requests.append(request)
        return httpx.Response(200, json={})

    client = make_client(handler, limiter)
    with pytest.raises(TmdbRateLimitedError):
        await client.get_popular()
    await client.close()

    assert sent_requests == []
    # Our own limit says nothing about TMDB's health, so the breaker must
    # not count it as a TMDB failure.
    assert client.circuit_breaker.state == BREAKER_CLOSED
    assert client.circuit_breaker.failure_times == []


async def test_every_retry_takes_its_own_token(fake_redis, clock, fake_sleep):
    limiter = make_limiter(fake_redis, clock, fake_sleep)
    attempts = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"title": "Fight Club"})

    client = make_client(handler, limiter)
    await client.get_movie(550)
    await client.close()

    # Two real requests reached TMDB, so two of the three tokens are gone.
    tokens_left = float(await fake_redis.hget(RATE_LIMIT_KEY, "tokens"))
    assert len(attempts) == 2
    assert tokens_left == 1


async def test_rate_limited_route_falls_back_like_any_tmdb_failure(client, fake_tmdb_client):
    # The /tmdb routes treat TmdbRateLimitedError like any other TmdbError:
    # a cached copy if there is one, otherwise local data. Here the fake
    # TMDB raises it directly.
    async def rate_limited_popular(page=1):
        raise TmdbRateLimitedError("pretend we are over the limit")

    fake_tmdb_client.get_popular = rate_limited_popular

    response = await client.get("/api/v1/tmdb/popular")

    assert response.status_code == 200
    assert response.json()["degraded"] is True
