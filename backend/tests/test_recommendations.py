"""Tests for /recommendations, using the small fake dataset from conftest.py."""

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
