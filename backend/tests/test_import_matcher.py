"""Tests for deciding which movie a row of an imported file means.

The local catalogue fixture (conftest.py) has Fight Club (1999), The
Matrix (1999) and Toy Story (1995). TMDB search results are set per test
through fake_tmdb_client.search_results_by_query.
"""

import pytest

from app.services.import_matcher import ImportMatcher
from app.services.local_catalogue import normalize_title

SOLARIS_1972 = {"id": 593, "title": "Solaris", "original_title": "Солярис", "release_date": "1972-02-05"}
SOLARIS_2002 = {"id": 2103, "title": "Solaris", "original_title": "Solaris", "release_date": "2002-11-27"}
ALIEN = {"id": 348, "title": "Alien", "release_date": "1979-05-25"}
ALIENS = {"id": 679, "title": "Aliens", "release_date": "1986-07-18"}
AMELIE = {"id": 194, "title": "Amélie", "original_title": "Le Fabuleux Destin d'Amélie Poulain", "release_date": "2001-04-25"}


@pytest.fixture
def matcher(local_catalogue, fake_tmdb_client, movie_cache):
    return ImportMatcher(local_catalogue, fake_tmdb_client, movie_cache)


def search_calls(fake_tmdb_client):
    calls = []
    for call in fake_tmdb_client.calls:
        if call[0] == "search":
            calls.append(call)
    return calls


# --- normalize_title --------------------------------------------------------


def test_normalize_title_ignores_case_accents_and_punctuation():
    assert normalize_title("  Amélie ") == "amelie"
    assert normalize_title("Spider-Man: No Way Home") == "spider man no way home"
    assert normalize_title("Fast & Furious") == normalize_title("Fast and Furious")


# --- Local catalogue first --------------------------------------------------


async def test_exact_title_and_year_matches_locally_without_tmdb(matcher, fake_tmdb_client):
    result = await matcher.match("fight club", 1999)

    assert result.status == "matched"
    assert result.movie["id"] == 550
    assert result.from_local_catalogue is True
    assert fake_tmdb_client.calls == []


async def test_wrong_year_is_not_a_local_match(matcher, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["fight club"] = []

    await matcher.match("Fight Club", 2005)

    assert len(search_calls(fake_tmdb_client)) == 1


async def test_without_a_year_tmdb_is_searched(matcher, fake_tmdb_client):
    await matcher.match("Fight Club", None)

    assert len(search_calls(fake_tmdb_client)) == 1


# --- TMDB search and scoring ------------------------------------------------


async def test_same_title_different_years_without_year_is_ambiguous(matcher, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["solaris"] = [SOLARIS_1972, SOLARIS_2002]

    result = await matcher.match("Solaris", None)

    assert result.status == "ambiguous"
    candidate_ids = []
    for candidate in result.candidates:
        candidate_ids.append(candidate["tmdb_id"])
    assert candidate_ids == [593, 2103]
    assert result.candidates[0]["year"] == 1972


async def test_year_picks_between_same_titles(matcher, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["solaris"] = [SOLARIS_1972, SOLARIS_2002]

    result = await matcher.match("Solaris", 2002)

    assert result.status == "matched"
    assert result.movie["id"] == 2103
    assert result.from_local_catalogue is False


async def test_one_year_off_still_matches(matcher, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["solaris"] = [SOLARIS_1972, SOLARIS_2002]

    result = await matcher.match("Solaris", 2003)

    assert result.status == "matched"
    assert result.movie["id"] == 2103


async def test_exact_title_beats_a_similar_one(matcher, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["alien"] = [ALIENS, ALIEN]

    result = await matcher.match("Alien", None)

    assert result.status == "matched"
    assert result.movie["id"] == 348


async def test_original_title_and_accents_count(matcher, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["amelie"] = [AMELIE]

    result = await matcher.match("Amelie", 2001)

    assert result.status == "matched"
    assert result.movie["id"] == 194


async def test_right_title_wrong_year_is_ambiguous_not_matched(matcher, fake_tmdb_client):
    # Only the 1972 film comes back, but the file says 2010.
    fake_tmdb_client.search_results_by_query["solaris"] = [SOLARIS_1972]

    result = await matcher.match("Solaris", 2010)

    assert result.status == "ambiguous"
    assert len(result.candidates) == 1


async def test_no_similar_title_fails(matcher, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["qwertyuiop"] = [ALIEN]

    result = await matcher.match("qwertyuiop", None)

    assert result.status == "failed"
    assert result.error_message is not None


async def test_at_most_three_candidates(matcher, fake_tmdb_client):
    same_title_movies = []
    for number in range(5):
        same_title_movies.append({"id": 9000 + number, "title": "Hamlet", "release_date": f"19{60 + number}-01-01"})
    fake_tmdb_client.search_results_by_query["hamlet"] = same_title_movies

    result = await matcher.match("Hamlet", None)

    assert result.status == "ambiguous"
    assert len(result.candidates) == 3


async def test_search_answers_are_cached(matcher, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["solaris"] = [SOLARIS_1972, SOLARIS_2002]

    await matcher.match("Solaris", 2002)
    await matcher.match("solaris", 1972)

    assert len(search_calls(fake_tmdb_client)) == 1
