"""Tests for the Redis cache in front of TMDB (app/services/cache.py).

The cache uses fakeredis (see conftest.py), so no Redis has to be running.
fake_tmdb_client.calls shows how often "TMDB" was really asked: a HIT must
not add a call, a MISS must add exactly one.
"""

import json
import time

from app.services.cache import (
    KEEP_STALE_FOR,
    MOVIE_DETAILS_TTL,
    POPULAR_TTL,
    POSTER_TTL,
    get_poster_url_with_cache,
    make_cache_key,
)

FIGHT_CLUB_ID = 550
UNKNOWN_MOVIE_ID = 999999

# A few seconds of slack for TTL checks, in case the test machine is slow.
TTL_SLACK_SECONDS = 5


async def test_first_request_is_a_miss_and_second_is_a_hit(client, fake_tmdb_client):
    first_response = await client.get("/api/v1/tmdb/popular")
    second_response = await client.get("/api/v1/tmdb/popular")

    assert first_response.headers["X-Cache"] == "MISS"
    assert second_response.headers["X-Cache"] == "HIT"
    # Both answers are the same, but TMDB was only asked once.
    assert second_response.json() == first_response.json()
    assert fake_tmdb_client.calls == [("popular", 1)]


async def test_different_pages_are_cached_separately(client, fake_tmdb_client):
    await client.get("/api/v1/tmdb/popular", params={"page": 1})
    response = await client.get("/api/v1/tmdb/popular", params={"page": 2})

    assert response.headers["X-Cache"] == "MISS"
    assert fake_tmdb_client.calls == [("popular", 1), ("popular", 2)]


async def test_search_ignores_case_and_spaces(client, fake_tmdb_client):
    await client.get("/api/v1/tmdb/search", params={"q": "Fight Club"})
    response = await client.get("/api/v1/tmdb/search", params={"q": "  fight club "})

    assert response.headers["X-Cache"] == "HIT"
    assert len(fake_tmdb_client.calls) == 1


async def test_movie_details_are_cached(client, fake_tmdb_client):
    await client.get(f"/api/v1/tmdb/movie/{FIGHT_CLUB_ID}")
    response = await client.get(f"/api/v1/tmdb/movie/{FIGHT_CLUB_ID}")

    assert response.headers["X-Cache"] == "HIT"
    assert response.json()["title"] == "Fight Club"
    assert fake_tmdb_client.calls == [("movie", FIGHT_CLUB_ID)]


async def test_each_route_uses_its_own_ttl(client, fake_redis):
    await client.get("/api/v1/tmdb/popular")
    await client.get(f"/api/v1/tmdb/movie/{FIGHT_CLUB_ID}")

    # ttl() asks Redis how many seconds are left before it deletes the key.
    # Redis keeps each entry for its TTL plus the stale period.
    popular_seconds_left = await fake_redis.ttl(make_cache_key("popular", "page=1"))
    details_seconds_left = await fake_redis.ttl(make_cache_key("movie", FIGHT_CLUB_ID))

    popular_kept_for = POPULAR_TTL + KEEP_STALE_FOR
    details_kept_for = MOVIE_DETAILS_TTL + KEEP_STALE_FOR
    assert popular_kept_for - TTL_SLACK_SECONDS <= popular_seconds_left <= popular_kept_for
    assert details_kept_for - TTL_SLACK_SECONDS <= details_seconds_left <= details_kept_for

    # The end of the fresh period is saved inside the entry itself.
    saved_entry = json.loads(await fake_redis.get(make_cache_key("popular", "page=1")))
    seconds_still_fresh = saved_entry["fresh_until"] - time.time()
    assert POPULAR_TTL - TTL_SLACK_SECONDS <= seconds_still_fresh <= POPULAR_TTL


async def test_a_tmdb_failure_is_not_cached(client, fake_tmdb_client):
    fake_tmdb_client.is_down = True
    failed_response = await client.get("/api/v1/tmdb/popular")

    fake_tmdb_client.is_down = False
    next_response = await client.get("/api/v1/tmdb/popular")

    # During the outage the answer came from local data (see test_local_fallback.py).
    assert failed_response.json()["degraded"] is True
    # TMDB was asked again instead of the outage answer being replayed from the cache.
    assert next_response.status_code == 200
    assert next_response.headers["X-Cache"] == "MISS"
    assert "degraded" not in next_response.json()


async def test_not_found_is_not_cached(client, fake_tmdb_client):
    await client.get(f"/api/v1/tmdb/movie/{UNKNOWN_MOVIE_ID}")
    response = await client.get(f"/api/v1/tmdb/movie/{UNKNOWN_MOVIE_ID}")

    assert response.status_code == 404
    assert len(fake_tmdb_client.calls) == 2


async def test_api_still_works_when_redis_is_down(client, fake_tmdb_client, fake_redis_server):
    fake_redis_server.connected = False

    first_response = await client.get("/api/v1/tmdb/popular")
    second_response = await client.get("/api/v1/tmdb/popular")

    # No cache, so every request goes to TMDB, but nobody gets an error.
    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert second_response.headers["X-Cache"] == "MISS"
    assert len(fake_tmdb_client.calls) == 2


async def test_movie_poster_is_cached_for_a_week(
    logged_in_client, fake_tmdb_client, fake_recommender_data, fake_redis
):
    # Movie id 1 is "The Matrix" in fake_recommender_data.
    await logged_in_client.get("/api/v1/movie/The Matrix")
    response = await logged_in_client.get("/api/v1/movie/The Matrix")

    assert response.json()["poster"] == "https://image.example/poster-1.jpg"
    assert fake_tmdb_client.calls == [("poster", 1)]

    seconds_left = await fake_redis.ttl(make_cache_key("poster", 1))
    assert POSTER_TTL - TTL_SLACK_SECONDS <= seconds_left <= POSTER_TTL


class TmdbWithoutPoster:
    """get_poster_url returns None, which is what TmdbClient does when TMDB fails."""

    def __init__(self):
        self.call_count = 0

    async def get_poster_url(self, movie_id):
        self.call_count += 1
        return None


async def test_missing_poster_is_not_cached(movie_cache):
    tmdb_without_poster = TmdbWithoutPoster()

    first_poster = await get_poster_url_with_cache(movie_cache, tmdb_without_poster, 1)
    second_poster = await get_poster_url_with_cache(movie_cache, tmdb_without_poster, 1)

    assert first_poster is None
    assert second_poster is None
    # Asked twice: a None might mean "TMDB was down", so it is never saved.
    assert tmdb_without_poster.call_count == 2
