"""A Redis cache in front of TMDB, using the "cache-aside" pattern.

Cache-aside means our code (not Redis) is in charge:

    1. Look for the answer in Redis.
    2. Found it (a HIT): return it. TMDB is not called at all.
    3. Not there (a MISS): ask TMDB, save the answer in Redis with an
       expiry time (the TTL), then return it.

When the TTL runs out, Redis deletes the entry by itself, so the next
request is a MISS and fetches a fresh copy from TMDB.

The cache must never break the app. If Redis is down or slow, every
lookup simply counts as a MISS and we go straight to TMDB, exactly like
before the cache existed.

One MovieCache is created when the app starts (see lifespan in
app/main.py) and shared by every request, like the TmdbClient.
"""

import json
import logging
from typing import Any, Awaitable, Callable, Optional

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.services.tmdb import TmdbClient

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

# Every key starts with this, so our entries are easy to find in Redis
# (for example with: redis-cli --scan --pattern "tmdb:*").
KEY_PREFIX = "tmdb"

# If Redis does not answer within half a second, give up and treat it as a
# MISS. Waiting longer would make the cache slower than just asking TMDB.
REDIS_TIMEOUT_SECONDS = 0.5

# Values for the X-Cache response header.
CACHE_HIT = "HIT"
CACHE_MISS = "MISS"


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
        await self.redis_client.aclose()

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


async def get_from_cache_or_tmdb(
    movie_cache: MovieCache,
    key: str,
    ttl_seconds: int,
    fetch_from_tmdb: Callable[[], Awaitable[Any]],
) -> tuple[Any, str]:
    """The cache-aside steps described at the top of this file.

    fetch_from_tmdb is a function with no arguments that asks TMDB, for
    example: lambda: tmdb_client.get_popular(page). It is only called on a MISS.

    Returns two things: the data, and "HIT" or "MISS" for the X-Cache header.

    If TMDB raises an error, nothing is saved and the error goes up to the
    caller, so a failure is never cached and the next request tries again.
    """
    cached_data = await movie_cache.get(key)
    if cached_data is not None:
        return cached_data, CACHE_HIT

    fresh_data = await fetch_from_tmdb()
    await movie_cache.set(key, fresh_data, ttl_seconds)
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
