"""Everything that talks to TMDB (The Movie Database) lives in this file.

The rest of the app never builds a TMDB URL itself. It asks a TmdbClient,
which takes care of five things every call needs:

    timeout   a call that gets no answer within 3 seconds is given up,
              so a slow TMDB cannot freeze our API
    retries   timeouts and 5xx server errors are tried again, up to 3
              attempts in total, waiting a little longer each time
    breaker   after 5 failed calls in 30 seconds we stop calling TMDB
              for 60 seconds (see CircuitBreaker below)
    limit     all our processes together send TMDB at most 40 requests
              per second (see TmdbRateLimiter below)
    errors    every failure turns into one of the exceptions below, which
              app/main.py turns into a clean JSON error for the browser

One TmdbClient is created when the app starts (see lifespan in
app/main.py) and shared by every request. Sharing it lets httpx reuse
open connections to TMDB instead of opening a new one for every call.
"""

import asyncio
import logging
import time
from datetime import datetime
from typing import Optional

import httpx
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.orm import Session
from tenacity import (
    AsyncRetrying,
    before_sleep_log,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from app.models import Movie

logger = logging.getLogger(__name__)

TMDB_BASE_URL = "https://api.themoviedb.org/3"
POSTER_BASE_URL = "https://image.tmdb.org/t/p/w500"

# How long to wait for TMDB before giving up on one attempt.
REQUEST_TIMEOUT_SECONDS = 3.0

# 1 normal attempt + 2 retries.
MAX_ATTEMPTS = 3

# Wait about 0.5 s before the first retry and about 1 s before the second.
# "Jitter" adds a random extra of up to 0.5 s, so when many requests fail
# at the same moment they do not all retry at the same moment too.
DEFAULT_RETRY_WAIT = wait_exponential_jitter(initial=0.5, max=4, jitter=0.5)

# Circuit breaker settings: 5 failed calls within 30 seconds opens the
# breaker, and it then stays open (no calls to TMDB) for 60 seconds.
BREAKER_FAILURE_THRESHOLD = 5
BREAKER_FAILURE_WINDOW_SECONDS = 30
BREAKER_OPEN_SECONDS = 60

# Outbound rate limit settings. TMDB allows roughly 50 requests per second
# from one IP address, so we aim for 40 to leave a safety margin. Up to 40
# requests may go out at once after a quiet moment (the "burst").
RATE_LIMIT_REQUESTS_PER_SECOND = 40
RATE_LIMIT_BURST = 40
# How long a request may wait for its turn before giving up. A user is
# waiting on the other end, so it is short. A bulk job (week 4) can create
# its own client with a longer wait.
RATE_LIMIT_MAX_WAIT_SECONDS = 2.0
# The one Redis key every API process and worker shares.
RATE_LIMIT_KEY = "tmdb:rate_limit"
# If Redis does not answer within half a second, send the request anyway.
RATE_LIMIT_REDIS_TIMEOUT_SECONDS = 0.5


class TmdbError(Exception):
    """TMDB could not give us an answer (down, too slow, or refused the request)."""


class TmdbNotFoundError(TmdbError):
    """TMDB answered, and the answer was "this movie does not exist" (404)."""


class TmdbCircuitOpenError(TmdbError):
    """We did not even try: TMDB failed too often recently, so the breaker is open."""


class TmdbRateLimitedError(TmdbError):
    """We did not even try: we are sending TMDB too many requests, and waiting would take too long."""


# The three states a circuit breaker can be in.
BREAKER_CLOSED = "closed"
BREAKER_OPEN = "open"
BREAKER_HALF_OPEN = "half_open"


class CircuitBreaker:
    """Stops us from calling TMDB while it is clearly down.

    The name comes from the electrical switch, so "closed" is the normal
    state (current flows, calls go through) and "open" means cut off:

        closed      Calls go through. Every failure is remembered. When
                    5 failures happen within 30 seconds, switch to open.
        open        Calls are refused straight away, without asking TMDB.
                    After 60 seconds, switch to half-open.
        half-open   Calls go through again as a test. The first success
                    switches back to closed. The first failure switches
                    back to open for another 60 seconds.

    Why bother? When TMDB is down, every call would wait for the 3-second
    timeout and its retries, about 10 seconds in total. With the breaker
    open, the same call fails in microseconds, our users get an answer
    (from the cache) much faster, and TMDB is not flooded with requests
    while it is trying to recover.

    The state lives in this Python process only. Every API process has its
    own breaker and finds out on its own that TMDB is down, which is fine.
    """

    def __init__(
        self,
        failure_threshold: int = BREAKER_FAILURE_THRESHOLD,
        failure_window_seconds: float = BREAKER_FAILURE_WINDOW_SECONDS,
        open_seconds: float = BREAKER_OPEN_SECONDS,
        clock=time.monotonic,
    ):
        """clock exists for the tests, so they can move time forward without sleeping.

        time.monotonic is used instead of time.time because it never jumps
        backwards when the computer's clock is adjusted.
        """
        self.failure_threshold = failure_threshold
        self.failure_window_seconds = failure_window_seconds
        self.open_seconds = open_seconds
        self.clock = clock

        self.state = BREAKER_CLOSED
        # When each recent failure happened, oldest first.
        self.failure_times = []
        # When the breaker last switched to open.
        self.opened_at = None

    def allow_request(self) -> bool:
        """Return True if a call to TMDB may be made right now."""
        if self.state != BREAKER_OPEN:
            return True

        seconds_open = self.clock() - self.opened_at
        if seconds_open < self.open_seconds:
            return False

        # The waiting time is over, let calls through again to test TMDB.
        logger.info("TMDB circuit breaker is half-open, trying TMDB again")
        self.state = BREAKER_HALF_OPEN
        return True

    def record_success(self):
        if self.state == BREAKER_HALF_OPEN:
            logger.info("TMDB answered again, circuit breaker is closed")

        self.state = BREAKER_CLOSED
        self.failure_times = []

    def record_failure(self):
        now = self.clock()

        if self.state == BREAKER_HALF_OPEN:
            # The test call failed, so TMDB is still down. Wait again.
            self.open_breaker(now)
            return

        self.failure_times.append(now)
        self.forget_old_failures(now)

        if len(self.failure_times) >= self.failure_threshold:
            self.open_breaker(now)

    def forget_old_failures(self, now: float):
        """Drop failures that happened longer ago than the failure window."""
        recent_failure_times = []
        for failure_time in self.failure_times:
            seconds_ago = now - failure_time
            if seconds_ago <= self.failure_window_seconds:
                recent_failure_times.append(failure_time)
        self.failure_times = recent_failure_times

    def open_breaker(self, now: float):
        logger.warning(
            "TMDB circuit breaker is OPEN: not calling TMDB for the next %s seconds",
            self.open_seconds,
        )
        self.state = BREAKER_OPEN
        self.opened_at = now
        self.failure_times = []


# The token bucket, as a Lua script that runs inside Redis.
#
# Redis runs a script from start to finish without running any other
# command in between. So when many API processes ask for a token at the
# same moment, each one sees the bucket exactly as the previous one left
# it, and two processes can never take the same last token.
#
#   KEYS[1]  the bucket's key
#   ARGV[1]  the most tokens the bucket can hold (the burst)
#   ARGV[2]  how many tokens are added back per second
#   ARGV[3]  the current time, in seconds
#
# Returns "0" when a token was taken, or else how many seconds to wait
# until the next token arrives. It is returned as text because Redis would
# cut a Lua decimal number down to a whole number.
TOKEN_BUCKET_SCRIPT = """
local capacity = tonumber(ARGV[1])
local tokens_per_second = tonumber(ARGV[2])
local now = tonumber(ARGV[3])

local saved = redis.call('HMGET', KEYS[1], 'tokens', 'updated_at')
local tokens = tonumber(saved[1])
local updated_at = tonumber(saved[2])

-- A bucket nobody has used recently starts full.
if tokens == nil then
    tokens = capacity
    updated_at = now
end

-- Add the tokens that arrived since the last call, up to the capacity.
if now > updated_at then
    local seconds_passed = now - updated_at
    tokens = math.min(capacity, tokens + seconds_passed * tokens_per_second)
    updated_at = now
end

local seconds_to_wait = 0
if tokens >= 1 then
    tokens = tokens - 1
else
    seconds_to_wait = (1 - tokens) / tokens_per_second
end

redis.call('HSET', KEYS[1], 'tokens', tokens, 'updated_at', updated_at)
-- An unused bucket would be full again after a few seconds anyway, so
-- let Redis delete it instead of keeping it forever.
redis.call('EXPIRE', KEYS[1], 60)

return tostring(seconds_to_wait)
"""


class TmdbRateLimiter:
    """Keeps all of our processes together under TMDB's request limit.

    It is a "token bucket" kept in Redis:

        - The bucket holds up to 40 tokens and starts full.
        - Every request to TMDB must take one token first.
        - Tokens flow back in at 40 per second.
        - With no token left, the request waits for the next one.

    So after a quiet moment up to 40 requests can go out at once, but over
    any longer period we never send more than 40 per second.

    Why in Redis and not in Python like the circuit breaker? The limit is
    on our whole service: two API processes plus the week 4 import worker
    all share one TMDB allowance. If each process counted on its own, each
    would think it may send 40 per second, and together they would go over.
    Keeping the one bucket in Redis lets them all count together.

    If Redis is down, requests are let through without a token. The
    limiter must never be the reason the app stops working, and the
    timeouts and the circuit breaker still protect TMDB.
    """

    def __init__(
        self,
        redis_client: Redis,
        requests_per_second: float = RATE_LIMIT_REQUESTS_PER_SECOND,
        burst: int = RATE_LIMIT_BURST,
        max_wait_seconds: float = RATE_LIMIT_MAX_WAIT_SECONDS,
        clock=time.time,
        sleep=asyncio.sleep,
    ):
        """clock and sleep exist for the tests, so they can control time.

        time.time is used (not time.monotonic like the circuit breaker)
        because the time is sent to Redis and compared with times sent by
        other processes, and time.time is the clock they all share.
        """
        self.redis_client = redis_client
        self.requests_per_second = requests_per_second
        self.burst = burst
        self.max_wait_seconds = max_wait_seconds
        self.clock = clock
        self.sleep = sleep
        # register_script sends the script to Redis once and afterwards
        # calls it by a short hash instead of resending the whole text.
        self.token_bucket = redis_client.register_script(TOKEN_BUCKET_SCRIPT)

    @classmethod
    def from_url(cls, redis_url: str) -> "TmdbRateLimiter":
        """Create a limiter connected to a real Redis, for example redis://localhost:6379/0."""
        redis_client = Redis.from_url(
            redis_url,
            socket_connect_timeout=RATE_LIMIT_REDIS_TIMEOUT_SECONDS,
            socket_timeout=RATE_LIMIT_REDIS_TIMEOUT_SECONDS,
        )
        return cls(redis_client)

    async def close(self):
        await self.redis_client.aclose()

    async def try_to_take_token(self) -> float:
        """Take a token if there is one. Return 0 if we got it, or else the seconds to wait."""
        arguments = [self.burst, self.requests_per_second, self.clock()]
        try:
            answer = await self.token_bucket(keys=[RATE_LIMIT_KEY], args=arguments)
        except RedisError as error:
            logger.warning("Redis rate limiter failed, letting the TMDB request through: %s", error)
            return 0

        seconds_to_wait = float(answer)
        return seconds_to_wait

    async def wait_for_turn(self):
        """Return once this request may be sent to TMDB.

        Raises TmdbRateLimitedError instead of waiting longer than
        max_wait_seconds in total.
        """
        seconds_waited = 0.0

        while True:
            seconds_to_wait = await self.try_to_take_token()
            if seconds_to_wait == 0:
                return

            if seconds_waited + seconds_to_wait > self.max_wait_seconds:
                raise TmdbRateLimitedError(
                    f"Too many TMDB requests: would have to wait more than {self.max_wait_seconds} seconds"
                )

            await self.sleep(seconds_to_wait)
            seconds_waited = seconds_waited + seconds_to_wait
            # Other requests may have been waiting for the same token, so
            # ask again instead of assuming it is ours now.


def should_retry(error: BaseException) -> bool:
    """Decide whether a failed attempt is worth trying again.

    Retry only problems that might go away by themselves:
      - a timeout (TMDB was slow this time)
      - a 5xx status (something broke on TMDB's side)

    Never retry a 4xx status such as 401 (bad API key) or 404 (no such
    movie). The request itself is wrong, so sending it again gives the
    same answer and only wastes time.
    """
    if isinstance(error, httpx.TimeoutException):
        return True

    if isinstance(error, httpx.HTTPStatusError):
        status_code = error.response.status_code
        if status_code >= 500:
            return True

    return False


class TmdbClient:
    def __init__(
        self,
        api_key: str,
        transport=None,
        retry_wait=DEFAULT_RETRY_WAIT,
        circuit_breaker: Optional[CircuitBreaker] = None,
        rate_limiter: Optional[TmdbRateLimiter] = None,
    ):
        """Create a client. Call close() when you are done with it.

        transport, retry_wait and circuit_breaker exist for the tests: a test
        can pass a fake transport so no real request leaves the machine, a
        zero wait so the retry tests do not have to sleep, and a breaker
        with a fake clock.

        rate_limiter is optional: without one, requests are not rate
        limited. The app passes one (see lifespan in app/main.py). The
        client does not close it, because whoever created it owns it.
        """
        self.retry_wait = retry_wait
        self.rate_limiter = rate_limiter

        if circuit_breaker is None:
            circuit_breaker = CircuitBreaker()
        self.circuit_breaker = circuit_breaker

        self.http_client = httpx.AsyncClient(
            base_url=TMDB_BASE_URL,
            timeout=REQUEST_TIMEOUT_SECONDS,
            # Sent with every request, so no method has to remember it.
            params={"api_key": api_key},
            transport=transport,
        )

    async def close(self):
        await self.http_client.aclose()

    # --- The low-level request --------------------------------------------

    async def send_one_attempt(self, path: str, params: dict) -> httpx.Response:
        """Send the request once. Raise an error for a 5xx so it gets retried."""
        # Every attempt, retries included, is a real request to TMDB, so
        # every attempt needs its own token. TmdbRateLimitedError is not
        # retried (should_retry says no), and it is not caught in get_json,
        # so it reaches the caller like any other TmdbError.
        if self.rate_limiter is not None:
            await self.rate_limiter.wait_for_turn()

        response = await self.http_client.get(path, params=params)

        if response.status_code >= 500:
            # raise_for_status() raises httpx.HTTPStatusError, which
            # should_retry() recognises.
            response.raise_for_status()

        return response

    async def get_json(self, path: str, params: Optional[dict] = None) -> dict:
        """GET a TMDB path, with timeout and retries, and return the JSON body.

        Raises TmdbNotFoundError for a 404, TmdbCircuitOpenError when the
        circuit breaker is open, TmdbRateLimitedError when we would have to
        wait too long to stay under TMDB's limit, and TmdbError for any
        other problem.
        """
        if params is None:
            params = {}

        if not self.circuit_breaker.allow_request():
            raise TmdbCircuitOpenError(f"Skipped {path}: TMDB circuit breaker is open")

        retrying = AsyncRetrying(
            stop=stop_after_attempt(MAX_ATTEMPTS),
            wait=self.retry_wait,
            retry=retry_if_exception(should_retry),
            # Log a warning before each retry, so retries show up in the logs.
            before_sleep=before_sleep_log(logger, logging.WARNING),
            # After the last attempt, raise the real error (for example the
            # timeout) instead of tenacity's own RetryError wrapper.
            reraise=True,
        )

        # Only these two kinds of error count as a failure for the breaker,
        # because they mean TMDB itself is unwell. A 404 or 401 below is
        # TMDB working fine and telling us our request was wrong, and
        # TmdbRateLimitedError is our own limit, not a problem with TMDB.
        try:
            response = await retrying(self.send_one_attempt, path, params)
        except httpx.TimeoutException as error:
            self.circuit_breaker.record_failure()
            raise TmdbError(f"TMDB did not answer {path} in time") from error
        except httpx.HTTPError as error:
            # Covers the 5xx errors that ran out of retries, and network
            # problems such as "connection refused".
            self.circuit_breaker.record_failure()
            raise TmdbError(f"TMDB request to {path} failed: {error}") from error

        self.circuit_breaker.record_success()

        if response.status_code == 404:
            raise TmdbNotFoundError(f"TMDB has nothing at {path}")

        if response.status_code != 200:
            # Any other 4xx, for example 401 when the API key is wrong.
            raise TmdbError(f"TMDB answered {path} with status {response.status_code}")

        return response.json()

    # --- One method per TMDB endpoint we use ------------------------------

    async def get_popular(self, page: int = 1) -> dict:
        return await self.get_json("/movie/popular", {"page": page})

    async def get_now_playing(self, page: int = 1) -> dict:
        return await self.get_json("/movie/now_playing", {"page": page})

    async def discover_by_genre(self, genre_id: int, page: int = 1) -> dict:
        params = {
            "with_genres": genre_id,
            "sort_by": "popularity.desc",
            "page": page,
        }
        return await self.get_json("/discover/movie", params)

    async def search(self, query: str, page: int = 1) -> dict:
        # httpx encodes the query safely, so spaces and symbols are fine here.
        return await self.get_json("/search/movie", {"query": query, "page": page})

    async def get_movie(self, movie_id: int) -> dict:
        return await self.get_json(f"/movie/{movie_id}")

    async def get_poster_url(self, movie_id: int) -> Optional[str]:
        """Return the full poster URL, or None if there is none.

        A missing poster should never break a page, so any TMDB problem
        here returns None instead of raising.
        """
        try:
            movie_data = await self.get_movie(movie_id)
        except TmdbError as error:
            print(f"Could not fetch poster for movie {movie_id}: {error}")
            return None

        poster_path = movie_data.get("poster_path")
        if not poster_path:
            return None
        return f"{POSTER_BASE_URL}{poster_path}"


async def get_or_create_movie(
    db: Session, tmdb_client: TmdbClient, movie_id: int
) -> Optional[Movie]:
    """Return the movie from our own table, copying it from TMDB the first time.

    Returns None if TMDB does not know the movie. If TMDB is down, the
    TmdbError is not caught here, so the user gets a 502 error instead of
    a wrong "movie not found".
    """
    movie = db.get(Movie, movie_id)
    if movie:
        return movie

    try:
        data = await tmdb_client.get_movie(movie_id)
    except TmdbNotFoundError:
        return None

    release_date = None
    if data.get("release_date"):
        release_date = datetime.strptime(data["release_date"], "%Y-%m-%d")

    movie = Movie(
        id=movie_id,
        title=data["title"],
        overview=data.get("overview"),
        poster_path=data.get("poster_path"),
        release_date=release_date,
    )
    db.add(movie)
    db.commit()
    return movie
