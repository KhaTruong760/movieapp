from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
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
