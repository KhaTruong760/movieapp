"""Decide which movie one line of an imported file means.

The worker (backend/worker.py) calls ImportMatcher.match() for every row.
It tries two places, cheapest and most certain first:

    1. The local catalogue (the 10,000-movie CSV). If exactly one movie has
       exactly this title and year, that is the answer. No network call.
    2. A TMDB search for the title, through the same Redis cache the
       /tmdb/search route uses. Each result gets a score (see below).

Scoring a TMDB search result:

    title   1.0 when the normalized titles are equal (see normalize_title).
            Otherwise how similar they are (0 to 1), times 0.8, so a near
            miss like "Aliens" always scores well below an exact "Alien".
            Results less than 80% similar are thrown away.
    year    only when the file gives a year: 1.0 for the same year, 0.5
            for one year off (festival and cinema release dates often
            differ), 0 otherwise.

The best result is a match when it is clearly ahead of the second best.
When the top scores are close (for example two films called "Solaris" and
no year in the file), we do not guess: the row becomes "ambiguous" and the
top three are saved so the user can pick.

This file does not touch the database. It only answers "which movie?".
"""

from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional

from app.services.cache import SEARCH_TTL, MovieCache, get_from_cache_or_tmdb, make_cache_key
from app.services.local_catalogue import LocalCatalogue, normalize_title, year_from_release_date
from app.services.tmdb import TmdbClient

# Results whose title is less similar than this are not the same movie.
MIN_TITLE_SIMILARITY = 0.8

# A title that is only similar, not equal, counts for at most this much.
FUZZY_TITLE_WEIGHT = 0.8

YEAR_SCORE_SAME_YEAR = 1.0
YEAR_SCORE_ONE_YEAR_OFF = 0.5

# The best result must beat the second best by at least this much to be
# picked automatically. Otherwise the row is ambiguous.
CLOSE_SCORE_GAP = 0.15

# How many choices an ambiguous row offers the user.
MAX_CANDIDATES = 3


@dataclass
class MatchResult:
    # "matched", "ambiguous" or "failed", the same words as import_rows.status.
    status: str
    # For "matched": the movie, shaped like a TMDB search result
    # (id, title, overview, poster_path, release_date).
    movie: Optional[dict] = None
    # True when the movie came from the local catalogue, which has no posters.
    from_local_catalogue: bool = False
    # For "ambiguous": the choices to offer, saved in import_rows.candidates.
    candidates: Optional[list[dict]] = None
    # For "failed": why, saved in import_rows.error_message.
    error_message: Optional[str] = None


@dataclass
class ScoredMovie:
    movie: dict
    score: float
    year_score: float


class ImportMatcher:
    def __init__(self, local_catalogue: LocalCatalogue, tmdb_client: TmdbClient, movie_cache: MovieCache):
        self.local_catalogue = local_catalogue
        self.tmdb_client = tmdb_client
        self.movie_cache = movie_cache

    async def match(self, title: str, year: Optional[int]) -> MatchResult:
        """Find the movie for one row.

        A TmdbError (TMDB down, circuit open) is not caught here: the
        worker decides what to do with a failed batch.
        """
        if year is not None:
            local_movies = self.local_catalogue.find_by_title_and_year(title, year)
            if len(local_movies) == 1:
                return MatchResult(status="matched", movie=local_movies[0], from_local_catalogue=True)

        search_results = await self.search_tmdb(title)
        return pick_best_result(title, year, search_results)

    async def search_tmdb(self, title: str) -> list[dict]:
        # The same cache key the /tmdb/search route builds, so a title the
        # website already searched for costs no TMDB request, and the other
        # way round.
        normalized_query = title.strip().lower()
        key = make_cache_key("search", f"q={normalized_query}", "page=1")

        async def fetch_from_tmdb():
            return await self.tmdb_client.search(title, 1)

        data, cache_status = await get_from_cache_or_tmdb(self.movie_cache, key, SEARCH_TTL, fetch_from_tmdb)
        return data.get("results", [])


def pick_best_result(title: str, year: Optional[int], search_results: list[dict]) -> MatchResult:
    scored_movies = []
    for movie in search_results:
        scored_movie = score_movie(title, year, movie)
        if scored_movie is not None:
            scored_movies.append(scored_movie)

    if len(scored_movies) == 0:
        return MatchResult(status="failed", error_message="No movie with this title was found.")

    # Highest score first. Python's sort keeps equal scores in TMDB's own
    # order, which puts the more relevant result first.
    scored_movies.sort(key=get_score, reverse=True)
    best = scored_movies[0]

    best_is_clearly_ahead = True
    if len(scored_movies) > 1:
        second_best = scored_movies[1]
        if best.score - second_best.score < CLOSE_SCORE_GAP:
            best_is_clearly_ahead = False

    # When the file gives a year, the movie must be from that year or the
    # one next to it. "Dune 2021" must not quietly become Dune (1984).
    year_is_acceptable = True
    if year is not None and best.year_score == 0:
        year_is_acceptable = False

    if best_is_clearly_ahead and year_is_acceptable:
        return MatchResult(status="matched", movie=best.movie)

    candidates = []
    for scored_movie in scored_movies[:MAX_CANDIDATES]:
        candidates.append(make_candidate(scored_movie.movie))
    return MatchResult(status="ambiguous", candidates=candidates)


def score_movie(title: str, year: Optional[int], movie: dict) -> Optional[ScoredMovie]:
    """Score one search result, or return None if its title is too different."""
    similarity = title_similarity(title, movie)
    if similarity < MIN_TITLE_SIMILARITY:
        return None

    if similarity == 1.0:
        title_score = 1.0
    else:
        title_score = similarity * FUZZY_TITLE_WEIGHT

    year_score = 0.0
    movie_year = year_from_release_date(movie.get("release_date"))
    if year is not None and movie_year is not None:
        years_apart = abs(year - movie_year)
        if years_apart == 0:
            year_score = YEAR_SCORE_SAME_YEAR
        elif years_apart == 1:
            year_score = YEAR_SCORE_ONE_YEAR_OFF

    return ScoredMovie(movie=movie, score=title_score + year_score, year_score=year_score)


def title_similarity(title: str, movie: dict) -> float:
    """How alike the row's title is to the movie's, from 0 to 1.

    Checks the original title too, so "Amélie" in a file matches the movie
    TMDB lists as "Amélie" even when its English title is different.
    """
    normalized_title = normalize_title(title)

    movie_titles = []
    if movie.get("title"):
        movie_titles.append(movie["title"])
    if movie.get("original_title"):
        movie_titles.append(movie["original_title"])

    best_similarity = 0.0
    for movie_title in movie_titles:
        normalized_movie_title = normalize_title(movie_title)
        if normalized_movie_title == normalized_title:
            return 1.0
        similarity = SequenceMatcher(None, normalized_title, normalized_movie_title).ratio()
        if similarity > best_similarity:
            best_similarity = similarity
    return best_similarity


def get_score(scored_movie: ScoredMovie) -> float:
    return scored_movie.score


def make_candidate(movie: dict) -> dict:
    """The few fields the "pick the right movie" screen needs."""
    return {
        "tmdb_id": movie["id"],
        "title": movie.get("title"),
        "year": year_from_release_date(movie.get("release_date")),
        "poster_path": movie.get("poster_path"),
    }
