from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies import get_current_user, get_tmdb_client
from app.models import Favorite, Movie, MovieRating, User, Viewed, Watchlist
from app.schemas import MovieIdBody, RatingUpdate
from app.services.tmdb import TmdbClient, get_or_create_movie

router = APIRouter()


def movie_to_dict(m: Movie) -> dict:
    return {
        "movie_id": m.id,
        "title": m.title,
        "overview": m.overview,
        "poster_path": m.poster_path,
        "release_date": m.release_date.isoformat() if m.release_date else None,
    }


@router.get("/watchlist")
def watchlist(current: User = Depends(get_current_user)):
    return [movie_to_dict(m) for m in current.watchlist]


@router.post("/watchlist/add")
async def add_to_watchlist(
    payload: MovieIdBody,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    if not payload.id:
        raise HTTPException(status_code=400, detail="TMDB ID is required")

    movie = await get_or_create_movie(db, tmdb_client, payload.id)
    if not movie:
        raise HTTPException(status_code=404, detail="Movie not found in TMDB")

    existing = (
        db.query(Watchlist)
        .filter_by(user_id=current.id, movie_id=payload.id)
        .first()
    )
    if existing:
        return {"message": "Movie already in watchlist"}

    db.add(Watchlist(user_id=current.id, movie_id=payload.id))
    db.commit()
    return JSONResponse({"message": "Movie added to watchlist"}, status_code=201)


@router.post("/watchlist/remove")
def remove_from_watchlist(
    payload: MovieIdBody,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    if not payload.id:
        raise HTTPException(status_code=400, detail="TMDB ID is required")

    entry = (
        db.query(Watchlist)
        .filter_by(user_id=current.id, movie_id=payload.id)
        .first()
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Movie not in watchlist")

    db.delete(entry)
    db.commit()
    return {"message": "Movie removed from watchlist"}


@router.get("/rating/{movie_id}")
def get_ratings(
    movie_id: int,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    movie = db.get(Movie, movie_id)
    if not movie:
        raise HTTPException(status_code=404, detail="Movie not found")

    user_rating = (
        db.query(MovieRating)
        .filter_by(user_id=current.id, movie_id=movie_id)
        .first()
    )
    return {
        "movieID": movie_id,
        "userRating": user_rating.rating if user_rating else None,
    }


@router.post("/rating/update")
async def update_rating(
    payload: RatingUpdate,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    if payload.rating < 1 or payload.rating > 5:
        raise HTTPException(
            status_code=400, detail="Rating must be an integer between 1 and 5"
        )

    movie = await get_or_create_movie(db, tmdb_client, payload.movieID)
    if not movie:
        raise HTTPException(status_code=404, detail="Movie not found in TMDB")

    user_rating = (
        db.query(MovieRating)
        .filter_by(user_id=current.id, movie_id=payload.movieID)
        .first()
    )
    if user_rating:
        user_rating.rating = payload.rating
        user_rating.rated_at = datetime.now()
    else:
        user_rating = MovieRating(
            user_id=current.id, movie_id=payload.movieID, rating=payload.rating
        )
        db.add(user_rating)

    db.commit()
    return {
        "message": "Rating updated successfully",
        "movieId": payload.movieID,
        "userRating": payload.rating,
    }


@router.get("/viewed")
def viewed(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    # One query: every viewed movie plus this user's rating for it (or None
    # if they have not rated it). This replaces one rating request per movie.
    rating_belongs_to_this_movie_and_user = and_(
        MovieRating.movie_id == Movie.id,
        MovieRating.user_id == current.id,
    )
    rows = (
        db.query(Movie, MovieRating.rating)
        .join(Viewed, Viewed.movie_id == Movie.id)
        .outerjoin(MovieRating, rating_belongs_to_this_movie_and_user)
        .filter(Viewed.user_id == current.id)
        .order_by(Viewed.time_added)
        .all()
    )

    result = []
    for movie, user_rating in rows:
        movie_data = movie_to_dict(movie)
        movie_data["user_rating"] = user_rating
        result.append(movie_data)
    return result


@router.post("/viewed/add")
async def add_to_viewed(
    payload: MovieIdBody,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    if not payload.id:
        raise HTTPException(status_code=400, detail="TMDB ID is required")

    movie = await get_or_create_movie(db, tmdb_client, payload.id)
    if not movie:
        raise HTTPException(status_code=404, detail="Movie not found in TMDB")

    existed = (
        db.query(Viewed)
        .filter_by(user_id=current.id, movie_id=payload.id)
        .first()
    )
    if existed:
        return {"message": "Movie already in Viewed"}

    db.add(Viewed(user_id=current.id, movie_id=payload.id))
    db.commit()
    return JSONResponse({"message": "Movie added to Viewed"}, status_code=201)


@router.post("/viewed/remove")
def remove_from_viewed(
    payload: MovieIdBody,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    if not payload.id:
        raise HTTPException(status_code=400, detail="TMDB ID is required")

    entry = (
        db.query(Viewed)
        .filter_by(user_id=current.id, movie_id=payload.id)
        .first()
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Movie not in viewed")

    db.delete(entry)
    db.commit()
    return {"message": "Movie removed from viewed"}


@router.get("/favorites")
def favorites(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    movies = (
        db.query(Movie)
        .join(Favorite, Favorite.movie_id == Movie.id)
        .filter(Favorite.user_id == current.id)
        .order_by(Favorite.added_at)
        .all()
    )
    return [movie_to_dict(m) for m in movies]


@router.post("/favorites/add")
async def add_to_favorites(
    payload: MovieIdBody,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    if not payload.id:
        raise HTTPException(status_code=400, detail="TMDB ID is required")

    movie = await get_or_create_movie(db, tmdb_client, payload.id)
    if not movie:
        raise HTTPException(status_code=404, detail="Movie not found in TMDB")

    existing = (
        db.query(Favorite)
        .filter_by(user_id=current.id, movie_id=payload.id)
        .first()
    )
    if existing:
        return {"message": "Movie already in favorites"}

    db.add(Favorite(user_id=current.id, movie_id=payload.id))
    db.commit()
    return JSONResponse({"message": "Movie added to favorites"}, status_code=201)


@router.post("/favorites/remove")
def remove_from_favorites(
    payload: MovieIdBody,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    if not payload.id:
        raise HTTPException(status_code=400, detail="TMDB ID is required")

    entry = (
        db.query(Favorite)
        .filter_by(user_id=current.id, movie_id=payload.id)
        .first()
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Movie not in favorites")

    db.delete(entry)
    db.commit()
    return {"message": "Movie removed from favorites"}
