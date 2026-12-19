"""A Redis cache in front of TMDB, using the "cache-aside" pattern.

Cache-aside means our code (not Redis) is in charge:

    1. Look for the answer in Redis.
    2. Found it (a HIT): return it. TMDB is not called at all.
    3. Not there (a MISS): ask TMDB, save the answer in Redis with an
       expiry time (the TTL), then return it.

On top of that, TMDB answers use "stale-while-revalidate". Every entry
has two ages:

    fresh   younger than its TTL (for example 10 minutes for popular
            movies). Served as a normal HIT.
    stale   older than its TTL, but younger than TTL + KEEP_STALE_FOR.
            Served straight away as STALE, and at the same time a
            background task asks TMDB for a fresh copy for next time.
            If TMDB is down, that background task fails quietly and
            users keep getting the stale copy instead of an error page.

After TTL + KEEP_STALE_FOR, Redis deletes the entry by itself, so the next
request is a MISS and has to wait for TMDB.

The cache must never break the app. If Redis is down or slow, every
lookup simply counts as a MISS and we go straight to TMDB, exactly like
before the cache existed.

One MovieCache is created when the app starts (see lifespan in
app/main.py) and shared by every request, like the TmdbClient.
"""

import asyncio
import json
import logging
import time
from typing import Any, Awaitable, Callable, Optional

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.services.tmdb import TmdbClient, TmdbError

logger = logging.getLogger(__name__)

# How long each kind of answer stays in the cache, in seconds.
# Choosing a TTL is really a product question: "how out of date may this be?"
ONE_MINUTE = 60
ONE_HOUR = 60 * ONE_MINUTE
ONE_DAY = 24 * ONE_HOUR

# Lists change during the day, but nobody notices if they are 10 minutes old.
POPULAR_TTL = 10 * ONE_MINUTE
NOW_PLAYING_TTL = 10 * ONE_MINUTE
DISCOVER_TTL = 10 * ONE_MINUTE
# The same search gives the same results for a long time.
SEARCH_TTL = 1 * ONE_HOUR
# A movie's title, overview and runtime almost never change.
MOVIE_DETAILS_TTL = 1 * ONE_DAY
# A poster URL points at an image file that TMDB does not change.
POSTER_TTL = 7 * ONE_DAY

# How long an entry is kept after it stops being fresh, so it can still be
# served if TMDB is down. A day covers almost any TMDB outage. (The poster
# cache does not use this: see get_poster_url_with_cache.)
KEEP_STALE_FOR = 1 * ONE_DAY

# While one request refreshes a stale entry in the background, other
# requests for the same key must not start their own refresh. A small
# "refresh in progress" key in Redis marks it. It deletes itself after
# 30 seconds, which is longer than a TMDB call with all its retries takes.
REFRESH_LOCK_SECONDS = 30

# Every key starts with this, so our entries are easy to find in Redis
# (for example with: redis-cli --scan --pattern "tmdb:*").
KEY_PREFIX = "tmdb"

# If Redis does not answer within half a second, give up and treat it as a
# MISS. Waiting longer would make the cache slower than just asking TMDB.
REDIS_TIMEOUT_SECONDS = 0.5

# Values for the X-Cache response header.
CACHE_HIT = "HIT"
CACHE_MISS = "MISS"
CACHE_STALE = "STALE"


def make_cache_key(*parts: Any) -> str:
    """Join the parts into one key, for example ("popular", "page=2") -> "tmdb:popular:page=2"."""
    text_parts = [KEY_PREFIX]
    for part in parts:
        text_parts.append(str(part))
    return ":".join(text_parts)


class MovieCache:
    def __init__(self, redis_client: Redis):
        """Wrap a Redis client. Call close() when you are done with it.

        The client is passed in (instead of created here) so the tests can
        pass a fake Redis that lives in memory.
        """
        self.redis_client = redis_client

        # The background refreshes that are still running. asyncio only
        # keeps a weak reference to a task, so without this set a running
        # task could be garbage-collected before it finishes.
        self.background_tasks = set()

    @classmethod
    def from_url(cls, redis_url: str) -> "MovieCache":
        """Create a cache connected to a real Redis, for example redis://localhost:6379/0."""
        redis_client = Redis.from_url(
            redis_url,
            socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
            socket_timeout=REDIS_TIMEOUT_SECONDS,
        )
        return cls(redis_client)

    async def close(self):
        # Stop any refresh that is still running. It would only have saved
        # a newer copy, so nothing is lost.
        for task in self.background_tasks:
            task.cancel()
        await self.wait_for_background_refreshes()

        await self.redis_client.aclose()

    def start_background_refresh(self, refresh: Awaitable[None]):
        """Run the refresh without making the current request wait for it."""
        task = asyncio.create_task(refresh)
        self.background_tasks.add(task)
        # Once the task is finished, it no longer needs to be kept.
        task.add_done_callback(self.background_tasks.discard)

    async def wait_for_background_refreshes(self):
        """Wait until every running background refresh has finished.

        The app never needs this while serving requests. It is used at
        shutdown, and by the tests to check what a refresh did.
        """
        running_tasks = list(self.background_tasks)
        # return_exceptions=True: a cancelled task must not stop us
        # waiting for the others.
        await asyncio.gather(*running_tasks, return_exceptions=True)

    async def try_to_claim_refresh(self, key: str) -> bool:
        """Return True if this request may refresh the key, False if another one already is.

        nx=True means "only set it if it does not exist yet", and Redis
        does the check and the set as one step. So when two requests ask at
        the same moment, exactly one of them gets True.
        """
        lock_key = f"{key}:refreshing"
        try:
            claimed = await self.redis_client.set(lock_key, "1", nx=True, ex=REFRESH_LOCK_SECONDS)
        except RedisError as error:
            # If Redis is failing we could not save the fresh copy anyway.
            logger.warning("Redis lock failed for %s, skipping the refresh: %s", key, error)
            return False

        # redis-py returns True when the key was set and None when it existed.
        return claimed is True

    async def get(self, key: str) -> Optional[Any]:
        """Return the saved value, or None if there is none (or Redis is down)."""
        try:
            saved_text = await self.redis_client.get(key)
        except RedisError as error:
            logger.warning("Redis read failed for %s, treating it as a miss: %s", key, error)
            return None

        if saved_text is None:
            return None

        # Redis only stores text, so values are saved as JSON (see set()).
        return json.loads(saved_text)

    async def set(self, key: str, value: Any, ttl_seconds: int):
        """Save a value that Redis deletes by itself after ttl_seconds."""
        value_as_text = json.dumps(value)

        try:
            # ex= is the expiry time in seconds.
            await self.redis_client.set(key, value_as_text, ex=ttl_seconds)
        except RedisError as error:
            # Not being able to save is fine: the next request is just a MISS.
            logger.warning("Redis write failed for %s: %s", key, error)


def make_cache_entry(data: Any, ttl_seconds: int) -> dict:
    """Wrap TMDB's answer together with the moment it stops being fresh.

    Redis can only remember one expiry time per key, and it uses that one
    to delete the entry at the very end of the stale period. So the end of
    the fresh period has to be saved inside the value itself.

    time.time() (seconds since 1970) is used because the entry may be read
    by another API process, or after a restart, and they all share that clock.
    """
    fresh_until = time.time() + ttl_seconds
    return {"data": data, "fresh_until": fresh_until}


def is_valid_cache_entry(entry: Any) -> bool:
    """Check that a value from Redis has the shape make_cache_entry() builds.

    Entries saved before stale-while-revalidate existed are plain TMDB
    answers without "fresh_until". Those are treated as a miss.
    """
    if not isinstance(entry, dict):
        return False
    if "data" not in entry:
        return False
    if "fresh_until" not in entry:
        return False
    return True


async def save_tmdb_answer(movie_cache: MovieCache, key: str, data: Any, ttl_seconds: int):
    entry = make_cache_entry(data, ttl_seconds)
    # Redis deletes the entry once it is too old even to be served stale.
    seconds_until_deleted = ttl_seconds + KEEP_STALE_FOR
    await movie_cache.set(key, entry, seconds_until_deleted)


async def refresh_from_tmdb(
    movie_cache: MovieCache,
    key: str,
    ttl_seconds: int,
    fetch_from_tmdb: Callable[[], Awaitable[Any]],
):
    """Ask TMDB for a fresh copy and save it. Runs in the background.

    Nobody is waiting for this, so a TMDB error is only logged. The stale
    copy stays in Redis and keeps being served until TMDB is back.
    """
    try:
        fresh_data = await fetch_from_tmdb()
    except TmdbError as error:
        logger.warning("Background refresh of %s failed, still serving stale data: %s", key, error)
        return

    await save_tmdb_answer(movie_cache, key, fresh_data, ttl_seconds)


async def get_from_cache_or_tmdb(
    movie_cache: MovieCache,
    key: str,
    ttl_seconds: int,
    fetch_from_tmdb: Callable[[], Awaitable[Any]],
) -> tuple[Any, str]:
    """The cache-aside and stale-while-revalidate steps described at the top of this file.

    fetch_from_tmdb is a function with no arguments that asks TMDB, for
    example: lambda: tmdb_client.get_popular(page). It is called on a MISS,
    and in the background when the cached copy is stale.

    Returns two things: the data, and "HIT", "STALE" or "MISS" for the
    X-Cache header.

    On a MISS, if TMDB raises an error, nothing is saved and the error goes
    up to the caller, so a failure is never cached and the next request
    tries again.
    """
    entry = await movie_cache.get(key)

    if is_valid_cache_entry(entry):
        cached_data = entry["data"]

        is_fresh = time.time() < entry["fresh_until"]
        if is_fresh:
            return cached_data, CACHE_HIT

        # Stale: answer now with what we have, and refresh it for the next
        # request, unless another request is already refreshing it.
        if await movie_cache.try_to_claim_refresh(key):
            refresh = refresh_from_tmdb(movie_cache, key, ttl_seconds, fetch_from_tmdb)
            movie_cache.start_background_refresh(refresh)
        return cached_data, CACHE_STALE

    fresh_data = await fetch_from_tmdb()
    await save_tmdb_answer(movie_cache, key, fresh_data, ttl_seconds)
    return fresh_data, CACHE_MISS


async def get_poster_url_with_cache(
    movie_cache: MovieCache, tmdb_client: TmdbClient, movie_id: int
) -> Optional[str]:
    """Like TmdbClient.get_poster_url, but remembers each poster for 7 days.

    This does not use get_from_cache_or_tmdb, because get_poster_url
    returns None both when a movie has no poster and when TMDB failed.
    We cannot tell those apart, so we only save real URLs. Otherwise one
    short TMDB outage would hide a poster for a whole week.
    """
    key = make_cache_key("poster", movie_id)

    cached_poster_url = await movie_cache.get(key)
    if cached_poster_url is not None:
        return cached_poster_url

    poster_url = await tmdb_client.get_poster_url(movie_id)
    if poster_url:
        await movie_cache.set(key, poster_url, POSTER_TTL)
    return poster_url
