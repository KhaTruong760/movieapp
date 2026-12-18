"""Tests for the watchlist, favorites and ratings endpoints.

Movie ids 550 and 603 exist in the fake TMDB defined in conftest.py.
Any other id behaves like a movie TMDB does not know.
"""

import pytest

from app.models import Favorite, Movie, Watchlist

FIGHT_CLUB_ID = 550
THE_MATRIX_ID = 603
UNKNOWN_MOVIE_ID = 999999


# --- Watchlist --------------------------------------------------------------


async def test_watchlist_requires_login(client):
    response = await client.get("/api/v1/watchlist")

    assert response.status_code == 401


async def test_new_user_has_empty_watchlist(logged_in_client):
    response = await logged_in_client.get("/api/v1/watchlist")

    assert response.status_code == 200
    assert response.json() == []


async def test_add_movie_to_watchlist(logged_in_client):
    add_response = await logged_in_client.post("/api/v1/watchlist/add", json={"id": FIGHT_CLUB_ID})
    assert add_response.status_code == 201

    list_response = await logged_in_client.get("/api/v1/watchlist")
    watchlist = list_response.json()
    assert len(watchlist) == 1
    assert watchlist[0]["movie_id"] == FIGHT_CLUB_ID
    assert watchlist[0]["title"] == "Fight Club"
    assert watchlist[0]["release_date"] == "1999-10-15"


async def test_adding_a_movie_saves_its_details_locally(logged_in_client, db_session):
    await logged_in_client.post("/api/v1/watchlist/add", json={"id": FIGHT_CLUB_ID})

    # The first time a movie is used, its TMDB details are copied into our
    # own movies table so later requests do not need TMDB.
    saved_movie = db_session.get(Movie, FIGHT_CLUB_ID)
    assert saved_movie is not None
    assert saved_movie.title == "Fight Club"


async def test_adding_the_same_movie_twice_keeps_one_entry(logged_in_client, db_session):
    await logged_in_client.post("/api/v1/watchlist/add", json={"id": FIGHT_CLUB_ID})

    second_response = await logged_in_client.post("/api/v1/watchlist/add", json={"id": FIGHT_CLUB_ID})

    assert second_response.status_code == 200
    assert second_response.json() == {"message": "Movie already in watchlist"}
    assert db_session.query(Watchlist).count() == 1


async def test_add_unknown_movie_returns_404(logged_in_client):
    response = await logged_in_client.post("/api/v1/watchlist/add", json={"id": UNKNOWN_MOVIE_ID})

    assert response.status_code == 404
    assert response.json() == {"error": "Movie not found in TMDB"}


async def test_remove_movie_from_watchlist(logged_in_client):
    await logged_in_client.post("/api/v1/watchlist/add", json={"id": FIGHT_CLUB_ID})
    await logged_in_client.post("/api/v1/watchlist/add", json={"id": THE_MATRIX_ID})

    remove_response = await logged_in_client.post("/api/v1/watchlist/remove", json={"id": FIGHT_CLUB_ID})
    assert remove_response.status_code == 200

    list_response = await logged_in_client.get("/api/v1/watchlist")
    remaining_ids = []
    for movie in list_response.json():
        remaining_ids.append(movie["movie_id"])
    assert remaining_ids == [THE_MATRIX_ID]


async def test_remove_movie_not_in_watchlist_returns_404(logged_in_client):
    response = await logged_in_client.post("/api/v1/watchlist/remove", json={"id": FIGHT_CLUB_ID})

    assert response.status_code == 404
    assert response.json() == {"error": "Movie not in watchlist"}


# --- Favorites --------------------------------------------------------------


async def test_favorites_requires_login(client):
    response = await client.get("/api/v1/favorites")

    assert response.status_code == 401


async def test_new_user_has_no_favorites(logged_in_client):
    response = await logged_in_client.get("/api/v1/favorites")

    assert response.status_code == 200
    assert response.json() == []


async def test_add_movie_to_favorites(logged_in_client):
    add_response = await logged_in_client.post("/api/v1/favorites/add", json={"id": FIGHT_CLUB_ID})
    assert add_response.status_code == 201

    list_response = await logged_in_client.get("/api/v1/favorites")
    favorites = list_response.json()
    assert len(favorites) == 1
    assert favorites[0]["movie_id"] == FIGHT_CLUB_ID
    assert favorites[0]["title"] == "Fight Club"


async def test_favorites_are_listed_oldest_first(logged_in_client):
    await logged_in_client.post("/api/v1/favorites/add", json={"id": THE_MATRIX_ID})
    await logged_in_client.post("/api/v1/favorites/add", json={"id": FIGHT_CLUB_ID})

    list_response = await logged_in_client.get("/api/v1/favorites")
    favorite_ids = []
    for movie in list_response.json():
        favorite_ids.append(movie["movie_id"])
    assert favorite_ids == [THE_MATRIX_ID, FIGHT_CLUB_ID]


async def test_favoriting_the_same_movie_twice_keeps_one_entry(logged_in_client, db_session):
    await logged_in_client.post("/api/v1/favorites/add", json={"id": FIGHT_CLUB_ID})

    second_response = await logged_in_client.post("/api/v1/favorites/add", json={"id": FIGHT_CLUB_ID})

    assert second_response.status_code == 200
    assert second_response.json() == {"message": "Movie already in favorites"}
    assert db_session.query(Favorite).count() == 1


async def test_favorite_unknown_movie_returns_404(logged_in_client):
    response = await logged_in_client.post("/api/v1/favorites/add", json={"id": UNKNOWN_MOVIE_ID})

    assert response.status_code == 404
    assert response.json() == {"error": "Movie not found in TMDB"}


async def test_add_to_favorites_requires_login(client):
    response = await client.post("/api/v1/favorites/add", json={"id": FIGHT_CLUB_ID})

    assert response.status_code == 401


async def test_remove_movie_from_favorites(logged_in_client):
    await logged_in_client.post("/api/v1/favorites/add", json={"id": FIGHT_CLUB_ID})
    await logged_in_client.post("/api/v1/favorites/add", json={"id": THE_MATRIX_ID})

    remove_response = await logged_in_client.post("/api/v1/favorites/remove", json={"id": FIGHT_CLUB_ID})
    assert remove_response.status_code == 200

    list_response = await logged_in_client.get("/api/v1/favorites")
    remaining_ids = []
    for movie in list_response.json():
        remaining_ids.append(movie["movie_id"])
    assert remaining_ids == [THE_MATRIX_ID]


async def test_remove_movie_not_in_favorites_returns_404(logged_in_client):
    response = await logged_in_client.post("/api/v1/favorites/remove", json={"id": FIGHT_CLUB_ID})

    assert response.status_code == 404
    assert response.json() == {"error": "Movie not in favorites"}


# --- Ratings ----------------------------------------------------------------


# parametrize runs this one test several times, once per value. Each run
# shows up separately in the report, e.g. test_rating_outside_1_to_5_is_rejected[0].
@pytest.mark.parametrize("bad_rating", [0, 6, -1])
async def test_rating_outside_1_to_5_is_rejected(logged_in_client, bad_rating):
    body = {"movieID": FIGHT_CLUB_ID, "rating": bad_rating}

    response = await logged_in_client.post("/api/v1/rating/update", json=body)

    assert response.status_code == 400
    assert response.json() == {"error": "Rating must be an integer between 1 and 5"}


# The edges of the allowed range are where off-by-one bugs hide
# (for example "rating < 5" written instead of "rating <= 5").
@pytest.mark.parametrize("good_rating", [1, 5])
async def test_ratings_at_the_edges_are_accepted(logged_in_client, good_rating):
    body = {"movieID": FIGHT_CLUB_ID, "rating": good_rating}

    response = await logged_in_client.post("/api/v1/rating/update", json=body)

    assert response.status_code == 200
    assert response.json()["userRating"] == good_rating


async def test_rating_again_replaces_the_old_rating(logged_in_client):
    await logged_in_client.post("/api/v1/rating/update", json={"movieID": FIGHT_CLUB_ID, "rating": 2})
    await logged_in_client.post("/api/v1/rating/update", json={"movieID": FIGHT_CLUB_ID, "rating": 5})

    response = await logged_in_client.get(f"/api/v1/rating/{FIGHT_CLUB_ID}")

    assert response.status_code == 200
    assert response.json() == {"movieID": FIGHT_CLUB_ID, "userRating": 5}


async def test_rating_requires_login(client):
    body = {"movieID": FIGHT_CLUB_ID, "rating": 4}

    response = await client.post("/api/v1/rating/update", json=body)

    assert response.status_code == 401
