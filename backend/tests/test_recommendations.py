"""Tests for /recommendations, using the small fake dataset from conftest.py."""

import asyncio

import pytest

# Every test in this file uses the fake dataset, so apply the fixture to
# all of them here instead of repeating it in each test's parameters.
pytestmark = pytest.mark.usefixtures("fake_recommender_data")


async def test_recommendations_require_login(client):
    response = await client.get("/api/v1/recommendations", params={"movie": "The Matrix"})

    assert response.status_code == 401


async def test_recommendations_for_unknown_title_returns_404(logged_in_client):
    response = await logged_in_client.get(
        "/api/v1/recommendations", params={"movie": "A Movie That Does Not Exist"}
    )

    assert response.status_code == 404
    body = response.json()
    assert "not found" in body["error"]
    # The 404 also suggests titles the user could try instead.
    assert len(body["available_movies"]) > 0


async def test_recommendations_without_movie_parameter_returns_400(logged_in_client):
    response = await logged_in_client.get("/api/v1/recommendations")

    assert response.status_code == 400


async def test_recommendations_return_five_most_similar_movies(logged_in_client):
    response = await logged_in_client.get("/api/v1/recommendations", params={"movie": "The Matrix"})

    assert response.status_code == 200

    recommended_titles = []
    for recommendation in response.json()["recommendations"]:
        recommended_titles.append(recommendation["title"])

    # From the similarity row for "The Matrix" in conftest.py: highest first,
    # the movie itself left out, and the least similar one (Finding Nemo) cut.
    assert recommended_titles == [
        "The Matrix Reloaded",
        "Inception",
        "Blade Runner",
        "Interstellar",
        "Toy Story",
    ]


async def test_title_match_ignores_case(logged_in_client):
    response = await logged_in_client.get("/api/v1/recommendations", params={"movie": "the matrix"})

    assert response.status_code == 200
    first_recommendation = response.json()["recommendations"][0]
    assert first_recommendation["title"] == "The Matrix Reloaded"


async def test_each_recommendation_gets_its_own_poster(logged_in_client):
    response = await logged_in_client.get("/api/v1/recommendations", params={"movie": "The Matrix"})

    # FakeTmdbClient builds the poster URL from the movie id, so a poster
    # on the wrong movie would show up here.
    for recommendation in response.json()["recommendations"]:
        expected_poster = f"https://image.example/poster-{recommendation['id']}.jpg"
        assert recommendation["poster"] == expected_poster


async def test_posters_are_fetched_at_the_same_time(logged_in_client, fake_tmdb_client):
    # A slow pretend TMDB that counts how many poster requests are running
    # at once. One after another, that count would never go above 1.
    running_now = 0
    most_running_at_once = 0

    async def slow_get_poster_url(movie_id):
        nonlocal running_now, most_running_at_once
        running_now = running_now + 1
        most_running_at_once = max(most_running_at_once, running_now)
        await asyncio.sleep(0.05)
        running_now = running_now - 1
        return f"https://image.example/poster-{movie_id}.jpg"

    fake_tmdb_client.get_poster_url = slow_get_poster_url

    response = await logged_in_client.get("/api/v1/recommendations", params={"movie": "The Matrix"})

    assert response.status_code == 200
    assert most_running_at_once == 5


async def test_one_failing_poster_does_not_break_the_page(logged_in_client, fake_tmdb_client):
    async def get_poster_url_failing_for_inception(movie_id):
        if movie_id == 3:
            raise RuntimeError("something unexpected")
        return f"https://image.example/poster-{movie_id}.jpg"

    fake_tmdb_client.get_poster_url = get_poster_url_failing_for_inception

    response = await logged_in_client.get("/api/v1/recommendations", params={"movie": "The Matrix"})

    assert response.status_code == 200
    posters_by_title = {}
    for recommendation in response.json()["recommendations"]:
        posters_by_title[recommendation["title"]] = recommendation.get("poster")
    # Inception (id 3) has no poster, the other four still do.
    assert posters_by_title["Inception"] is None
    assert posters_by_title["Blade Runner"] == "https://image.example/poster-4.jpg"
