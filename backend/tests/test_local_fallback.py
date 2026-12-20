"""Tests for the local fallback in app/services/local_catalogue.py.

In every test below except the first, TMDB is down and Redis is empty, so
the only place left to answer from is our own data: the three-movie
catalogue from conftest.py (Fight Club, The Matrix, Toy Story) and the
`movies` table.
"""

import json
import time
from datetime import date

from app.models import Movie
from app.services.cache import KEEP_STALE_FOR, make_cache_key

FIGHT_CLUB_ID = 550
MATRIX_ID = 603
UNKNOWN_MOVIE_ID = 999999
DRAMA_GENRE_ID = 18
SCIENCE_FICTION_GENRE_ID = 878


def get_titles(response):
    titles = []
    for movie in response.json()["results"]:
        titles.append(movie["title"])
    return titles


async def test_local_data_is_not_used_while_tmdb_works(client):
    response = await client.get("/api/v1/tmdb/popular")

    assert response.status_code == 200
    assert "degraded" not in response.json()


async def test_popular_falls_back_to_the_catalogue(client, fake_tmdb_client):
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/popular")

    # A usable list instead of a 502, marked as degraded.
    assert response.status_code == 200
    assert response.headers["X-Cache"] == "MISS"
    body = response.json()
    assert body["degraded"] is True
    assert body["page"] == 1
    assert body["total_results"] == 3
    # Most popular first, like TMDB.
    assert get_titles(response) == ["The Matrix", "Fight Club", "Toy Story"]


async def test_cache_is_still_preferred_over_local_data(client, fake_tmdb_client, fake_redis):
    # A stale copy in Redis is closer to real TMDB data than the CSV is.
    cached_data = {"page": 1, "results": [{"id": 1, "title": "From The Cache"}]}
    one_minute_ago = time.time() - 60
    entry = {"data": cached_data, "fresh_until": one_minute_ago}
    key = make_cache_key("popular", "page=1")
    await fake_redis.set(key, json.dumps(entry), ex=KEEP_STALE_FOR)
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/popular")

    assert response.headers["X-Cache"] == "STALE"
    assert response.json() == cached_data


async def test_local_answers_are_not_cached(client, fake_tmdb_client):
    fake_tmdb_client.is_down = True
    await client.get("/api/v1/tmdb/popular")

    # TMDB comes back: the very next request must get real data, not the
    # degraded answer from a moment ago.
    fake_tmdb_client.is_down = False
    response = await client.get("/api/v1/tmdb/popular")

    assert response.headers["X-Cache"] == "MISS"
    assert "degraded" not in response.json()


async def test_now_playing_shows_the_newest_movies_first(client, fake_tmdb_client):
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/now_playing")

    assert response.json()["degraded"] is True
    assert get_titles(response) == ["Fight Club", "The Matrix", "Toy Story"]


async def test_discover_filters_by_genre_id(client, fake_tmdb_client):
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/discover", params={"genre": SCIENCE_FICTION_GENRE_ID})

    # The CSV says "Science Fiction"; the frontend asks for TMDB's id 878.
    assert get_titles(response) == ["The Matrix"]
    assert response.json()["results"][0]["genre_ids"] == [28, SCIENCE_FICTION_GENRE_ID]


async def test_page_past_the_end_is_empty(client, fake_tmdb_client):
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/popular", params={"page": 2})

    body = response.json()
    assert body["results"] == []
    assert body["total_pages"] == 1


async def test_search_matches_titles_ignoring_case(client, fake_tmdb_client):
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/search", params={"q": "  MATRIX "})

    assert response.json()["degraded"] is True
    assert get_titles(response) == ["The Matrix"]


async def test_search_includes_movies_from_our_database(client, fake_tmdb_client, db_session):
    # A movie a user saved, which the CSV does not have.
    db_session.add(Movie(id=1234, title="The Matrix Resurrections", release_date=date(2021, 12, 22)))
    db_session.commit()
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/search", params={"q": "matrix"})

    # CSV matches first, then the movies only our database knows.
    assert get_titles(response) == ["The Matrix", "The Matrix Resurrections"]
    assert response.json()["results"][1]["release_date"] == "2021-12-22"


async def test_search_treats_percent_sign_as_text(client, fake_tmdb_client, db_session):
    # In SQL LIKE, "%" means "anything". Searching for "%" must not match everything.
    db_session.add(Movie(id=1234, title="Some Saved Movie"))
    db_session.commit()
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/search", params={"q": "%"})

    assert response.json()["results"] == []


async def test_posters_come_from_our_database(client, fake_tmdb_client, db_session):
    # The CSV has no posters, but movies users saved do.
    db_session.add(Movie(id=FIGHT_CLUB_ID, title="Fight Club", poster_path="/fight-club.jpg"))
    db_session.commit()
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/popular")

    posters_by_title = {}
    for movie in response.json()["results"]:
        posters_by_title[movie["title"]] = movie["poster_path"]
    assert posters_by_title == {
        "The Matrix": None,
        "Fight Club": "/fight-club.jpg",
        "Toy Story": None,
    }


async def test_adding_a_poster_does_not_change_the_catalogue(
    client, fake_tmdb_client, db_session, local_catalogue
):
    db_session.add(Movie(id=FIGHT_CLUB_ID, title="Fight Club", poster_path="/fight-club.jpg"))
    db_session.commit()
    fake_tmdb_client.is_down = True

    await client.get("/api/v1/tmdb/popular")

    # Each answer is a copy. Otherwise one request's poster (or the
    # "degraded" flag) would leak into the shared catalogue.
    assert local_catalogue.movies_by_id[FIGHT_CLUB_ID]["poster_path"] is None


async def test_movie_details_from_the_catalogue(client, fake_tmdb_client):
    fake_tmdb_client.is_down = True

    response = await client.get(f"/api/v1/tmdb/movie/{FIGHT_CLUB_ID}")

    assert response.status_code == 200
    body = response.json()
    assert body["degraded"] is True
    assert body["title"] == "Fight Club"
    assert body["genres"] == [{"id": DRAMA_GENRE_ID, "name": "Drama"}]


async def test_movie_details_from_our_database(client, fake_tmdb_client, db_session):
    db_session.add(Movie(id=1234, title="Only In Our Database", poster_path="/only.jpg"))
    db_session.commit()
    fake_tmdb_client.is_down = True

    response = await client.get("/api/v1/tmdb/movie/1234")

    assert response.status_code == 200
    body = response.json()
    assert body["degraded"] is True
    assert body["title"] == "Only In Our Database"
    assert body["poster_path"] == "/only.jpg"


async def test_tmdb_not_found_is_still_a_404(client):
    # TMDB is up and says the movie does not exist. That is a real answer,
    # so the fallback must not be used to hide it.
    response = await client.get(f"/api/v1/tmdb/movie/{UNKNOWN_MOVIE_ID}")

    assert response.status_code == 404
