"""Proxy routes: the browser asks us, we ask TMDB.

Before these routes existed, the frontend called TMDB directly, which
meant the TMDB API key had to be shipped inside the JavaScript bundle
where anyone could read it. Now the key stays on the server.

Each route passes TMDB's JSON through unchanged, so the frontend gets the
same shape it got before (for example {"results": [...]} for lists).

Errors are handled in app/main.py: TmdbNotFoundError becomes a 404 and
any other TmdbError becomes a 502.
"""

from fastapi import APIRouter, Depends, Query

from app.dependencies import get_tmdb_client
from app.services.tmdb import TmdbClient

router = APIRouter(prefix="/tmdb")

# TMDB only serves pages 1 to 500 of any list.
FIRST_PAGE = 1
LAST_PAGE = 500


@router.get("/popular")
async def popular_movies(
    page: int = Query(default=1, ge=FIRST_PAGE, le=LAST_PAGE),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    return await tmdb_client.get_popular(page)


@router.get("/now_playing")
async def now_playing_movies(
    page: int = Query(default=1, ge=FIRST_PAGE, le=LAST_PAGE),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    return await tmdb_client.get_now_playing(page)


@router.get("/discover")
async def movies_by_genre(
    genre: int = Query(ge=1),
    page: int = Query(default=1, ge=FIRST_PAGE, le=LAST_PAGE),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    return await tmdb_client.discover_by_genre(genre, page)


@router.get("/search")
async def search_movies(
    q: str = Query(min_length=1, max_length=200),
    page: int = Query(default=1, ge=FIRST_PAGE, le=LAST_PAGE),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    return await tmdb_client.search(q, page)


@router.get("/movie/{movie_id}")
async def movie_details(
    movie_id: int,
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    return await tmdb_client.get_movie(movie_id)
