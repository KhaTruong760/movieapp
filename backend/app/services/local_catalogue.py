"""The last line of defence: answering from our own data when TMDB is unreachable.

The /tmdb/... routes try three places, in this order:

    1. Redis       a fresh or stale copy of an earlier TMDB answer
                   (see app/services/cache.py)
    2. TMDB        the real, up-to-date answer
    3. Local data  only when 1 and 2 both fail: the 10,000 movies in
                   top10K-TMDB-movies.csv, plus the movies in our own
                   `movies` table (every movie a user has ever saved)

The local answer has the same shape as TMDB's, so the frontend shows it
without any changes, plus "degraded": true so the frontend (and anyone
reading the response) can tell it is a reduced answer. It is reduced
because:

    - the CSV has no posters, so only movies from our `movies` table get one
    - "popular" means "popular when the CSV was made", not today
    - "now playing" is just the newest movies in the CSV
    - search matches titles only, not actors or keywords

A rough answer is still much better than an error page. Local answers are
never saved in Redis, so as soon as TMDB is back the next request gets the
real data again.

One LocalCatalogue is created when the app starts (see lifespan in
app/main.py) and shared by every request. It only reads the CSV once.
"""

import csv
import logging
import unicodedata
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.models import Movie
from app.services.cache import CACHE_MISS, MovieCache, get_from_cache_or_tmdb
from app.services.tmdb import TmdbError, TmdbNotFoundError

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
CATALOGUE_CSV_PATH = BACKEND_DIR / "top10K-TMDB-movies.csv"

# TMDB sends 20 movies per page, so we do the same.
MOVIES_PER_PAGE = 20

# The most movies a title search in our `movies` table may return.
MAX_DATABASE_SEARCH_RESULTS = 100

# The CSV stores genre names ("Drama,Crime"), but the frontend asks for
# genres by TMDB's numeric id (/discover?genre=18). These are TMDB's ids.
GENRE_IDS_BY_NAME = {
    "Action": 28,
    "Adventure": 12,
    "Animation": 16,
    "Comedy": 35,
    "Crime": 80,
    "Documentary": 99,
    "Drama": 18,
    "Family": 10751,
    "Fantasy": 14,
    "History": 36,
    "Horror": 27,
    "Music": 10402,
    "Mystery": 9648,
    "Romance": 10749,
    "Science Fiction": 878,
    "TV Movie": 10770,
    "Thriller": 53,
    "War": 10752,
    "Western": 37,
}

# The same table the other way round, for example 18 -> "Drama".
GENRE_NAMES_BY_ID = {}
for genre_name, genre_id in GENRE_IDS_BY_NAME.items():
    GENRE_NAMES_BY_ID[genre_id] = genre_name


def genre_names_from_text(genre_text: str) -> list[str]:
    """Turn "Drama,Crime" into ["Drama", "Crime"]. An empty cell gives []."""
    genre_names = []
    for name in genre_text.split(","):
        name = name.strip()
        if name:
            genre_names.append(name)
    return genre_names


def movie_from_csv_row(row: dict) -> dict:
    """Turn one CSV row (where every value is text) into a movie shaped like TMDB's.

    The CSV has no poster or backdrop, so those start as None. A poster
    may be filled in later from our `movies` table.
    """
    genre_ids = []
    for genre_name in genre_names_from_text(row["genre"]):
        genre_id = GENRE_IDS_BY_NAME.get(genre_name)
        if genre_id is not None:
            genre_ids.append(genre_id)

    return {
        "id": int(row["id"]),
        "title": row["title"],
        "overview": row["overview"],
        "release_date": row["release_date"],
        "original_language": row["original_language"],
        "genre_ids": genre_ids,
        "popularity": float(row["popularity"]),
        "vote_average": float(row["vote_average"]),
        "vote_count": int(row["vote_count"]),
        "poster_path": None,
        "backdrop_path": None,
    }


def make_page(movies: list[dict], page: int) -> dict:
    """Cut one page out of a full list, in the same shape TMDB uses for lists.

    Each movie is copied, so a caller can change the page (for example
    add a poster) without changing the catalogue itself.
    """
    total_results = len(movies)
    # Round up: 41 movies fill 3 pages (20 + 20 + 1).
    total_pages = (total_results + MOVIES_PER_PAGE - 1) // MOVIES_PER_PAGE

    first_index = (page - 1) * MOVIES_PER_PAGE
    last_index = first_index + MOVIES_PER_PAGE

    results = []
    for movie in movies[first_index:last_index]:
        results.append(dict(movie))

    return {
        "page": page,
        "results": results,
        "total_pages": total_pages,
        "total_results": total_results,
    }


def normalize_title(title: str) -> str:
    """Reduce a title to a simple form so small differences do not matter.

    "Amélie", "AMELIE" and " amelie " all become "amelie", and
    "Fast & Furious" and "Fast and Furious" both become "fast and furious".
    Used to compare titles typed by users with the titles TMDB uses.
    """
    # NFKD splits "é" into "e" plus a separate accent mark, which we drop.
    decomposed = unicodedata.normalize("NFKD", title)
    characters = []
    for character in decomposed:
        if unicodedata.combining(character):
            continue
        characters.append(character)
    text = "".join(characters).lower()

    text = text.replace("&", " and ")

    # Punctuation becomes a space, so "Spider-Man" and "Spider Man" match.
    cleaned_characters = []
    for character in text:
        if character.isalnum():
            cleaned_characters.append(character)
        else:
            cleaned_characters.append(" ")
    text = "".join(cleaned_characters)

    # split() with no argument also squeezes repeated spaces into one.
    words = text.split()
    return " ".join(words)


def year_from_release_date(release_date) -> Optional[int]:
    """Turn "1999-10-15" into 1999. Empty or missing dates give None."""
    if not release_date:
        return None
    try:
        return int(release_date[:4])
    except ValueError:
        return None


def get_popularity(movie: dict) -> float:
    return movie["popularity"]


def get_release_date(movie: dict) -> str:
    # Dates are saved as "YYYY-MM-DD" text, which sorts in date order.
    return movie["release_date"]


class LocalCatalogue:
    """The movies from the CSV file, kept in memory and ready to answer from."""

    def __init__(self, movies: list[dict]):
        self.movies_by_id = {}
        for movie in movies:
            self.movies_by_id[movie["id"]] = movie

        # Sort once here instead of on every request.
        self.movies_by_popularity = sorted(movies, key=get_popularity, reverse=True)
        self.movies_by_newest = sorted(movies, key=get_release_date, reverse=True)

        # For imports: (normalized title, year) -> every movie with exactly
        # that title and year. Usually one movie, rarely more.
        self.movies_by_title_and_year = {}
        for movie in movies:
            title_and_year = (normalize_title(movie["title"]), year_from_release_date(movie["release_date"]))
            if title_and_year not in self.movies_by_title_and_year:
                self.movies_by_title_and_year[title_and_year] = []
            self.movies_by_title_and_year[title_and_year].append(movie)

    @classmethod
    def from_csv_file(cls, csv_path: Path) -> "LocalCatalogue":
        """Read the CSV. A missing file gives an empty catalogue instead of a crash.

        The app works fine without the fallback as long as TMDB is up, so a
        missing file is worth a warning, not a refusal to start.
        """
        if not csv_path.exists():
            logger.warning("No local movie catalogue at %s, the TMDB fallback will be empty", csv_path)
            return cls([])

        movies = []
        with open(csv_path, newline="", encoding="utf-8") as csv_file:
            for row in csv.DictReader(csv_file):
                movies.append(movie_from_csv_row(row))

        logger.info("Loaded %s movies into the local catalogue", len(movies))
        return cls(movies)

    def get_popular(self, page: int) -> dict:
        return make_page(self.movies_by_popularity, page)

    def get_now_playing(self, page: int) -> dict:
        # We cannot know what is in cinemas today, so show the newest movies.
        return make_page(self.movies_by_newest, page)

    def discover_by_genre(self, genre_id: int, page: int) -> dict:
        matching_movies = []
        for movie in self.movies_by_popularity:
            if genre_id in movie["genre_ids"]:
                matching_movies.append(movie)
        return make_page(matching_movies, page)

    def search_titles(self, query: str) -> list[dict]:
        """Every movie whose title contains the query, ignoring case, most popular first."""
        lowercase_query = query.strip().lower()

        matching_movies = []
        for movie in self.movies_by_popularity:
            if lowercase_query in movie["title"].lower():
                matching_movies.append(movie)
        return matching_movies

    def find_by_title_and_year(self, title: str, year: int) -> list[dict]:
        """Every movie whose title (after normalize_title) and release year match exactly."""
        title_and_year = (normalize_title(title), year)
        return self.movies_by_title_and_year.get(title_and_year, [])

    def get_movie(self, movie_id: int) -> Optional[dict]:
        """Return one movie shaped like TMDB's movie details, or None if we do not have it."""
        movie = self.movies_by_id.get(movie_id)
        if movie is None:
            return None

        movie_details = dict(movie)
        # TMDB's details answer lists genres as {"id", "name"} objects
        # instead of genre_ids. The Recommend page reads them that way.
        genres = []
        for genre_id in movie["genre_ids"]:
            genre_name = GENRE_NAMES_BY_ID[genre_id]
            genres.append({"id": genre_id, "name": genre_name})
        movie_details["genres"] = genres
        return movie_details


# --- Our own `movies` table ---------------------------------------------------
#
# Every movie a user puts in a watchlist, favorites or viewed list is copied
# from TMDB into the `movies` table (see get_or_create_movie). Those rows
# have the poster the CSV is missing, and they include newer movies that
# are not in the CSV at all.


def movie_from_database_row(movie_row: Movie) -> dict:
    """Turn a `movies` row into the TMDB shape. Fields we do not store are left empty."""
    release_date = ""
    if movie_row.release_date:
        release_date = movie_row.release_date.isoformat()

    overview = ""
    if movie_row.overview:
        overview = movie_row.overview

    return {
        "id": movie_row.id,
        "title": movie_row.title,
        "overview": overview,
        "release_date": release_date,
        "genre_ids": [],
        "poster_path": movie_row.poster_path,
        "backdrop_path": None,
    }


def add_posters_from_database(db: Session, movies: list[dict]):
    """Fill in poster_path for every movie in the list that is in our `movies` table.

    Uses one query for the whole list, not one query per movie.
    """
    movie_ids = []
    for movie in movies:
        movie_ids.append(movie["id"])
    if not movie_ids:
        return

    movie_rows = db.query(Movie).filter(Movie.id.in_(movie_ids)).all()

    poster_paths_by_id = {}
    for movie_row in movie_rows:
        if movie_row.poster_path:
            poster_paths_by_id[movie_row.id] = movie_row.poster_path

    for movie in movies:
        poster_path = poster_paths_by_id.get(movie["id"])
        if poster_path:
            movie["poster_path"] = poster_path


def search_database_titles(db: Session, query: str) -> list[dict]:
    """Every movie in our `movies` table whose title contains the query, ignoring case."""
    # icontains becomes ILIKE '%query%' in SQL: "contains, ignoring case".
    # autoescape stops a % or _ typed by the user from acting as a wildcard.
    movie_rows = (
        db.query(Movie)
        .filter(Movie.title.icontains(query.strip(), autoescape=True))
        .order_by(Movie.title)
        .limit(MAX_DATABASE_SEARCH_RESULTS)
        .all()
    )

    movies = []
    for movie_row in movie_rows:
        movies.append(movie_from_database_row(movie_row))
    return movies


# --- What the routes call -----------------------------------------------------


def local_popular(catalogue: LocalCatalogue, db: Session, page: int) -> dict:
    data = catalogue.get_popular(page)
    add_posters_from_database(db, data["results"])
    return data


def local_now_playing(catalogue: LocalCatalogue, db: Session, page: int) -> dict:
    data = catalogue.get_now_playing(page)
    add_posters_from_database(db, data["results"])
    return data


def local_discover(catalogue: LocalCatalogue, db: Session, genre_id: int, page: int) -> dict:
    data = catalogue.discover_by_genre(genre_id, page)
    add_posters_from_database(db, data["results"])
    return data


def local_search(catalogue: LocalCatalogue, db: Session, query: str, page: int) -> dict:
    """Search both the CSV and our `movies` table, CSV matches first."""
    catalogue_matches = catalogue.search_titles(query)

    catalogue_ids = set()
    for movie in catalogue_matches:
        catalogue_ids.add(movie["id"])

    # Movies users saved that the CSV does not know, for example newer ones.
    database_only_matches = []
    for movie in search_database_titles(db, query):
        if movie["id"] not in catalogue_ids:
            database_only_matches.append(movie)

    all_matches = catalogue_matches + database_only_matches
    data = make_page(all_matches, page)
    add_posters_from_database(db, data["results"])
    return data


def local_movie_details(catalogue: LocalCatalogue, db: Session, movie_id: int) -> Optional[dict]:
    """Return the movie from the CSV or our `movies` table, or None if neither has it."""
    movie = catalogue.get_movie(movie_id)
    if movie is not None:
        add_posters_from_database(db, [movie])
        return movie

    movie_row = db.get(Movie, movie_id)
    if movie_row is not None:
        movie = movie_from_database_row(movie_row)
        movie["genres"] = []
        return movie

    return None


async def get_from_cache_tmdb_or_local(
    movie_cache: MovieCache,
    key: str,
    ttl_seconds: int,
    fetch_from_tmdb: Callable[[], Awaitable[Any]],
    read_local_data: Callable[[], Optional[dict]],
) -> tuple[Any, str]:
    """get_from_cache_or_tmdb, with our local data as a last resort.

    read_local_data is a function with no arguments that builds the local
    answer, for example: lambda: local_popular(catalogue, db, page). It
    returns None when we have nothing either (an unknown movie id).

    Returns the data and the X-Cache value, like get_from_cache_or_tmdb.
    A local answer is "MISS", because it did not come from the cache.
    """
    try:
        return await get_from_cache_or_tmdb(movie_cache, key, ttl_seconds, fetch_from_tmdb)
    except TmdbNotFoundError:
        # TMDB is working and says the movie does not exist. That is a
        # real answer (a 404), not an outage, so do not cover it up.
        raise
    except TmdbError as error:
        logger.warning("TMDB failed for %s, answering from local data: %s", key, error)

        # read_local_data runs normal (blocking) database code. Running it
        # in a worker thread keeps it from freezing every other request
        # that this async event loop is serving in the meantime.
        local_data = await run_in_threadpool(read_local_data)

        if local_data is None:
            # We do not know this movie either, so we cannot tell the user
            # whether it exists. Let the original error become a 502.
            raise

        local_data["degraded"] = True
        return local_data, CACHE_MISS
