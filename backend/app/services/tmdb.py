"""Everything that talks to TMDB (The Movie Database) lives in this file.

The rest of the app never builds a TMDB URL itself. It asks a TmdbClient,
which takes care of three things every call needs:

    timeout   a call that gets no answer within 3 seconds is given up,
              so a slow TMDB cannot freeze our API
    retries   timeouts and 5xx server errors are tried again, up to 3
              attempts in total, waiting a little longer each time
    errors    every failure turns into one of two exceptions below, which
              app/main.py turns into a clean JSON error for the browser

One TmdbClient is created when the app starts (see lifespan in
app/main.py) and shared by every request. Sharing it lets httpx reuse
open connections to TMDB instead of opening a new one for every call.
"""

import logging
from datetime import datetime
from typing import Optional

import httpx
from sqlalchemy.orm import Session
from tenacity import (
    AsyncRetrying,
    before_sleep_log,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from app.models import Movie

logger = logging.getLogger(__name__)

TMDB_BASE_URL = "https://api.themoviedb.org/3"
POSTER_BASE_URL = "https://image.tmdb.org/t/p/w500"

# How long to wait for TMDB before giving up on one attempt.
REQUEST_TIMEOUT_SECONDS = 3.0

# 1 normal attempt + 2 retries.
MAX_ATTEMPTS = 3

# Wait about 0.5 s before the first retry and about 1 s before the second.
# "Jitter" adds a random extra of up to 0.5 s, so when many requests fail
# at the same moment they do not all retry at the same moment too.
DEFAULT_RETRY_WAIT = wait_exponential_jitter(initial=0.5, max=4, jitter=0.5)


class TmdbError(Exception):
    """TMDB could not give us an answer (down, too slow, or refused the request)."""


class TmdbNotFoundError(TmdbError):
    """TMDB answered, and the answer was "this movie does not exist" (404)."""


def should_retry(error: BaseException) -> bool:
    """Decide whether a failed attempt is worth trying again.

    Retry only problems that might go away by themselves:
      - a timeout (TMDB was slow this time)
      - a 5xx status (something broke on TMDB's side)

    Never retry a 4xx status such as 401 (bad API key) or 404 (no such
    movie). The request itself is wrong, so sending it again gives the
    same answer and only wastes time.
    """
    if isinstance(error, httpx.TimeoutException):
        return True

    if isinstance(error, httpx.HTTPStatusError):
        status_code = error.response.status_code
        if status_code >= 500:
            return True

    return False


class TmdbClient:
    def __init__(self, api_key: str, transport=None, retry_wait=DEFAULT_RETRY_WAIT):
        """Create a client. Call close() when you are done with it.

        transport and retry_wait exist for the tests: a test can pass a fake
        transport so no real request leaves the machine, and a zero wait so
        the retry tests do not have to sleep.
        """
        self.retry_wait = retry_wait
        self.http_client = httpx.AsyncClient(
            base_url=TMDB_BASE_URL,
            timeout=REQUEST_TIMEOUT_SECONDS,
            # Sent with every request, so no method has to remember it.
            params={"api_key": api_key},
            transport=transport,
        )

    async def close(self):
        await self.http_client.aclose()

    # --- The low-level request --------------------------------------------

    async def send_one_attempt(self, path: str, params: dict) -> httpx.Response:
        """Send the request once. Raise an error for a 5xx so it gets retried."""
        response = await self.http_client.get(path, params=params)

        if response.status_code >= 500:
            # raise_for_status() raises httpx.HTTPStatusError, which
            # should_retry() recognises.
            response.raise_for_status()

        return response

    async def get_json(self, path: str, params: Optional[dict] = None) -> dict:
        """GET a TMDB path, with timeout and retries, and return the JSON body.

        Raises TmdbNotFoundError for a 404 and TmdbError for any other problem.
        """
        if params is None:
            params = {}

        retrying = AsyncRetrying(
            stop=stop_after_attempt(MAX_ATTEMPTS),
            wait=self.retry_wait,
            retry=retry_if_exception(should_retry),
            # Log a warning before each retry, so retries show up in the logs.
            before_sleep=before_sleep_log(logger, logging.WARNING),
            # After the last attempt, raise the real error (for example the
            # timeout) instead of tenacity's own RetryError wrapper.
            reraise=True,
        )

        try:
            response = await retrying(self.send_one_attempt, path, params)
        except httpx.TimeoutException as error:
            raise TmdbError(f"TMDB did not answer {path} in time") from error
        except httpx.HTTPError as error:
            # Covers the 5xx errors that ran out of retries, and network
            # problems such as "connection refused".
            raise TmdbError(f"TMDB request to {path} failed: {error}") from error

        if response.status_code == 404:
            raise TmdbNotFoundError(f"TMDB has nothing at {path}")

        if response.status_code != 200:
            # Any other 4xx, for example 401 when the API key is wrong.
            raise TmdbError(f"TMDB answered {path} with status {response.status_code}")

        return response.json()

    # --- One method per TMDB endpoint we use ------------------------------

    async def get_popular(self, page: int = 1) -> dict:
        return await self.get_json("/movie/popular", {"page": page})

    async def get_now_playing(self, page: int = 1) -> dict:
        return await self.get_json("/movie/now_playing", {"page": page})

    async def discover_by_genre(self, genre_id: int, page: int = 1) -> dict:
        params = {
            "with_genres": genre_id,
            "sort_by": "popularity.desc",
            "page": page,
        }
        return await self.get_json("/discover/movie", params)

    async def search(self, query: str, page: int = 1) -> dict:
        # httpx encodes the query safely, so spaces and symbols are fine here.
        return await self.get_json("/search/movie", {"query": query, "page": page})

    async def get_movie(self, movie_id: int) -> dict:
        return await self.get_json(f"/movie/{movie_id}")

    async def get_poster_url(self, movie_id: int) -> Optional[str]:
        """Return the full poster URL, or None if there is none.

        A missing poster should never break a page, so any TMDB problem
        here returns None instead of raising.
        """
        try:
            movie_data = await self.get_movie(movie_id)
        except TmdbError as error:
            print(f"Could not fetch poster for movie {movie_id}: {error}")
            return None

        poster_path = movie_data.get("poster_path")
        if not poster_path:
            return None
        return f"{POSTER_BASE_URL}{poster_path}"


async def get_or_create_movie(
    db: Session, tmdb_client: TmdbClient, movie_id: int
) -> Optional[Movie]:
    """Return the movie from our own table, copying it from TMDB the first time.

    Returns None if TMDB does not know the movie. If TMDB is down, the
    TmdbError is not caught here, so the user gets a 502 error instead of
    a wrong "movie not found".
    """
    movie = db.get(Movie, movie_id)
    if movie:
        return movie

    try:
        data = await tmdb_client.get_movie(movie_id)
    except TmdbNotFoundError:
        return None

    release_date = None
    if data.get("release_date"):
        release_date = datetime.strptime(data["release_date"], "%Y-%m-%d")

    movie = Movie(
        id=movie_id,
        title=data["title"],
        overview=data.get("overview"),
        poster_path=data.get("poster_path"),
        release_date=release_date,
    )
    db.add(movie)
    db.commit()
    return movie
