"""Tests for the /tmdb/... proxy routes, using FakeTmdbClient from conftest.py."""

FIGHT_CLUB_ID = 550
UNKNOWN_MOVIE_ID = 999999


async def test_popular_returns_tmdb_results(client, fake_tmdb_client):
    response = await client.get("/api/v1/tmdb/popular", params={"page": 3})

    assert response.status_code == 200
    assert response.json()["results"][0]["title"] == "Fight Club"
    assert fake_tmdb_client.calls == [("popular", 3)]


async def test_page_defaults_to_one(client, fake_tmdb_client):
    await client.get("/api/v1/tmdb/now_playing")

    assert fake_tmdb_client.calls == [("now_playing", 1)]


async def test_page_outside_tmdb_range_is_rejected(client, fake_tmdb_client):
    response = await client.get("/api/v1/tmdb/popular", params={"page": 0})

    assert response.status_code == 400
    # Bad input is stopped before it costs us a TMDB request.
    assert fake_tmdb_client.calls == []


async def test_discover_passes_the_genre(client, fake_tmdb_client):
    response = await client.get("/api/v1/tmdb/discover", params={"genre": 28, "page": 2})

    assert response.status_code == 200
    assert fake_tmdb_client.calls == [("discover", 28, 2)]


async def test_discover_requires_a_genre(client):
    response = await client.get("/api/v1/tmdb/discover")

    assert response.status_code == 400


async def test_search_passes_the_query(client, fake_tmdb_client):
    response = await client.get("/api/v1/tmdb/search", params={"q": "fight club"})

    assert response.status_code == 200
    assert fake_tmdb_client.calls == [("search", "fight club", 1)]


async def test_search_requires_a_query(client):
    response = await client.get("/api/v1/tmdb/search", params={"q": ""})

    assert response.status_code == 400


async def test_movie_details(client):
    response = await client.get(f"/api/v1/tmdb/movie/{FIGHT_CLUB_ID}")

    assert response.status_code == 200
    assert response.json()["title"] == "Fight Club"


async def test_unknown_movie_returns_404(client):
    response = await client.get(f"/api/v1/tmdb/movie/{UNKNOWN_MOVIE_ID}")

    assert response.status_code == 404
    assert response.json() == {"error": "Movie not found"}


async def test_tmdb_outage_returns_502_when_no_local_data_has_the_movie(
    client, fake_tmdb_client
):
    # Lists fall back to local data during an outage (see
    # test_local_fallback.py), but a movie we have no copy of cannot.
    fake_tmdb_client.is_down = True

    response = await client.get(f"/api/v1/tmdb/movie/{UNKNOWN_MOVIE_ID}")

    assert response.status_code == 502
    assert "error" in response.json()


async def test_adding_a_movie_while_tmdb_is_down_returns_502_not_404(
    logged_in_client, fake_tmdb_client
):
    # If TMDB is down we do not know whether the movie exists, so telling
    # the user "not found" would be a lie. 502 says "try again later".
    fake_tmdb_client.is_down = True

    response = await logged_in_client.post("/api/v1/watchlist/add", json={"id": FIGHT_CLUB_ID})

    assert response.status_code == 502
