"""Tests for stale-while-revalidate in app/services/cache.py.

Instead of waiting 10 real minutes for an entry to go stale, each test
writes an entry into the fake Redis whose "fresh_until" is already in the
past. That is exactly what a real entry looks like once its TTL has passed.

The refresh runs as a background task, so after a request the tests call
movie_cache.wait_for_background_refreshes() before checking what it did.
"""

import json
import time

from app.services.cache import KEEP_STALE_FOR, POPULAR_TTL, make_cache_key

POPULAR_PAGE_1_KEY = make_cache_key("popular", "page=1")

# What the planted stale entry holds. FakeTmdbClient answers with
# "Fight Club" instead, so the tests can tell old and new data apart.
OLD_POPULAR_DATA = {"page": 1, "results": [{"id": 1, "title": "An Old Movie"}]}


async def save_stale_entry(fake_redis, key, data):
    """Put an entry in Redis that stopped being fresh one minute ago."""
    one_minute_ago = time.time() - 60
    entry = {"data": data, "fresh_until": one_minute_ago}
    await fake_redis.set(key, json.dumps(entry), ex=KEEP_STALE_FOR)


async def test_stale_entry_is_served_and_refreshed_in_the_background(
    client, fake_tmdb_client, fake_redis, movie_cache
):
    await save_stale_entry(fake_redis, POPULAR_PAGE_1_KEY, OLD_POPULAR_DATA)

    stale_response = await client.get("/api/v1/tmdb/popular")
    await movie_cache.wait_for_background_refreshes()
    next_response = await client.get("/api/v1/tmdb/popular")

    # The first request did not wait for TMDB: it got the old data at once.
    assert stale_response.status_code == 200
    assert stale_response.headers["X-Cache"] == "STALE"
    assert stale_response.json() == OLD_POPULAR_DATA

    # Meanwhile TMDB was asked once, and the next request gets its answer.
    assert fake_tmdb_client.calls == [("popular", 1)]
    assert next_response.headers["X-Cache"] == "HIT"
    assert next_response.json()["results"][0]["title"] == "Fight Club"


async def test_refreshed_entry_gets_a_new_fresh_period(client, fake_redis, movie_cache):
    await save_stale_entry(fake_redis, POPULAR_PAGE_1_KEY, OLD_POPULAR_DATA)

    await client.get("/api/v1/tmdb/popular")
    await movie_cache.wait_for_background_refreshes()

    saved_entry = json.loads(await fake_redis.get(POPULAR_PAGE_1_KEY))
    seconds_still_fresh = saved_entry["fresh_until"] - time.time()
    assert POPULAR_TTL - 5 <= seconds_still_fresh <= POPULAR_TTL


async def test_stale_entry_is_served_while_tmdb_is_down(
    client, fake_tmdb_client, fake_redis, movie_cache
):
    await save_stale_entry(fake_redis, POPULAR_PAGE_1_KEY, OLD_POPULAR_DATA)
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/popular")
    await movie_cache.wait_for_background_refreshes()

    # The user gets the old list instead of a 502 error page.
    assert response.status_code == 200
    assert response.headers["X-Cache"] == "STALE"
    assert response.json() == OLD_POPULAR_DATA

    # The failed refresh did not delete or overwrite the stale copy.
    saved_entry = json.loads(await fake_redis.get(POPULAR_PAGE_1_KEY))
    assert saved_entry["data"] == OLD_POPULAR_DATA


async def test_only_one_refresh_runs_at_a_time(
    client, fake_tmdb_client, fake_redis, movie_cache
):
    # Make the refresh fail, so the entry stays stale for every request.
    await save_stale_entry(fake_redis, POPULAR_PAGE_1_KEY, OLD_POPULAR_DATA)
    fake_tmdb_client.is_down = True

    for _ in range(5):
        response = await client.get("/api/v1/tmdb/popular")
        assert response.headers["X-Cache"] == "STALE"
    await movie_cache.wait_for_background_refreshes()

    # Five stale answers, but TMDB was only asked once. The others saw the
    # "refresh in progress" key and left the refresh to the first request.
    assert fake_tmdb_client.calls == [("popular", 1)]


async def test_entry_in_the_old_format_counts_as_a_miss(client, fake_tmdb_client, fake_redis):
    # Before stale-while-revalidate, the cache saved TMDB's answer as it was,
    # without "fresh_until". Such leftovers must not crash the request.
    await fake_redis.set(POPULAR_PAGE_1_KEY, json.dumps(OLD_POPULAR_DATA))

    response = await client.get("/api/v1/tmdb/popular")

    assert response.status_code == 200
    assert response.headers["X-Cache"] == "MISS"
    assert fake_tmdb_client.calls == [("popular", 1)]
