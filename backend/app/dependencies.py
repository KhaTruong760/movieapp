from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.services.cache import MovieCache
from app.services.import_queue import ImportQueue
from app.services.local_catalogue import LocalCatalogue
from app.services.tmdb import TmdbClient


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def get_tmdb_client(request: Request) -> TmdbClient:
    """Hand an endpoint the one shared TmdbClient created at startup.

    Endpoints ask for it with Depends(get_tmdb_client) instead of importing
    it directly, so tests can swap in a fake with dependency_overrides.
    """
    return request.app.state.tmdb_client


def get_movie_cache(request: Request) -> MovieCache:
    """Hand an endpoint the one shared MovieCache created at startup.

    Works the same way as get_tmdb_client, so tests can swap in a cache
    backed by a fake, in-memory Redis.
    """
    return request.app.state.movie_cache


def get_local_catalogue(request: Request) -> LocalCatalogue:
    """Hand an endpoint the one shared LocalCatalogue loaded at startup.

    Works the same way as get_tmdb_client, so tests can swap in a small
    catalogue of their own instead of the 10,000-movie CSV.
    """
    return request.app.state.local_catalogue


def get_import_queue(request: Request) -> ImportQueue:
    """Hand an endpoint the one shared ImportQueue created at startup.

    Works the same way as get_tmdb_client, so tests can swap in a fake
    queue that just remembers which jobs were queued.
    """
    return request.app.state.import_queue
