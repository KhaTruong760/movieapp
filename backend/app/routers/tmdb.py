"""Proxy routes: the browser asks us, we ask TMDB.

Before these routes existed, the frontend called TMDB directly, which
meant the TMDB API key had to be shipped inside the JavaScript bundle
where anyone could read it. Now the key stays on the server.

Each route passes TMDB's JSON through unchanged, so the frontend gets the
same shape it got before (for example {"results": [...]} for lists).

Every answer is cached in Redis (see app/services/cache.py). The X-Cache
response header says where the answer came from: HIT means a fresh copy
from Redis, STALE means an older copy from Redis (a fresh one is being
fetched in the background), MISS means we had to ask TMDB. You can see it
in the browser's network tab.

Errors are handled in app/main.py: TmdbNotFoundError becomes a 404 and
any other TmdbError (including an open circuit breaker) becomes a 502.
"""

from fastapi import APIRouter, Depends, Query, Response

from app.dependencies import get_movie_cache, get_tmdb_client
from app.services.cache import (
    DISCOVER_TTL,
    MOVIE_DETAILS_TTL,
    NOW_PLAYING_TTL,
    POPULAR_TTL,
    SEARCH_TTL,
    MovieCache,
    get_from_cache_or_tmdb,
    make_cache_key,
)
from app.services.tmdb import TmdbClient

router = APIRouter(prefix="/tmdb")

# TMDB only serves pages 1 to 500 of any list.
FIRST_PAGE = 1
LAST_PAGE = 500


@router.get("/popular")
async def popular_movies(
    response: Response,
    page: int = Query(default=1, ge=FIRST_PAGE, le=LAST_PAGE),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
    movie_cache: MovieCache = Depends(get_movie_cache),
):
    key = make_cache_key("popular", f"page={page}")
    data, cache_status = await get_from_cache_or_tmdb(
        movie_cache, key, POPULAR_TTL, lambda: tmdb_client.get_popular(page)
    )
    response.headers["X-Cache"] = cache_status
    return data


@router.get("/now_playing")
async def now_playing_movies(
    response: Response,
    page: int = Query(default=1, ge=FIRST_PAGE, le=LAST_PAGE),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
    movie_cache: MovieCache = Depends(get_movie_cache),
):
    key = make_cache_key("now_playing", f"page={page}")
    data, cache_status = await get_from_cache_or_tmdb(
        movie_cache, key, NOW_PLAYING_TTL, lambda: tmdb_client.get_now_playing(page)
    )
    response.headers["X-Cache"] = cache_status
    return data


@router.get("/discover")
async def movies_by_genre(
    response: Response,
    genre: int = Query(ge=1),
    page: int = Query(default=1, ge=FIRST_PAGE, le=LAST_PAGE),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
    movie_cache: MovieCache = Depends(get_movie_cache),
):
    key = make_cache_key("discover", f"genre={genre}", f"page={page}")
    data, cache_status = await get_from_cache_or_tmdb(
        movie_cache, key, DISCOVER_TTL, lambda: tmdb_client.discover_by_genre(genre, page)
    )
    response.headers["X-Cache"] = cache_status
    return data


@router.get("/search")
async def search_movies(
    response: Response,
    q: str = Query(min_length=1, max_length=200),
    page: int = Query(default=1, ge=FIRST_PAGE, le=LAST_PAGE),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
    movie_cache: MovieCache = Depends(get_movie_cache),
):
    # TMDB ignores upper/lower case and surrounding spaces, so "Fight Club"
    # and " fight club" share one cache entry instead of two.
    normalized_query = q.strip().lower()
    key = make_cache_key("search", f"q={normalized_query}", f"page={page}")
    data, cache_status = await get_from_cache_or_tmdb(
        movie_cache, key, SEARCH_TTL, lambda: tmdb_client.search(q, page)
    )
    response.headers["X-Cache"] = cache_status
    return data


@router.get("/movie/{movie_id}")
async def movie_details(
    movie_id: int,
    response: Response,
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
    movie_cache: MovieCache = Depends(get_movie_cache),
):
    key = make_cache_key("movie", movie_id)
    data, cache_status = await get_from_cache_or_tmdb(
        movie_cache, key, MOVIE_DETAILS_TTL, lambda: tmdb_client.get_movie(movie_id)
    )
    response.headers["X-Cache"] = cache_status
    return data
