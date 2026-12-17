import pandas as pd
from fastapi import APIRouter, Depends, HTTPException

from app.dependencies import get_current_user, get_tmdb_client
from app.models import User
from app.services import recommender
from app.services.tmdb import TmdbClient

router = APIRouter()


@router.get("/movies")
def get_movies_list(search: str = ""):
    if recommender.movies_df is None:
        raise HTTPException(status_code=500, detail="Movie data not available")

    if search:
        filtered = recommender.movies_df[
            recommender.movies_df["title"].str.lower().str.contains(search.lower(), na=False)
        ]
        titles = filtered["title"].tolist()
    else:
        titles = recommender.movies_list.tolist()[:100]

    return {"movies": titles, "total": len(titles)}


@router.get("/movie/{movie_title}")
async def get_movie_details(
    movie_title: str,
    current: User = Depends(get_current_user),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    if recommender.movies_df is None:
        raise HTTPException(status_code=500, detail="Movie data not available")

    data = recommender.movies_df[recommender.movies_df["title"].str.lower() == movie_title.lower()]
    if data.empty:
        raise HTTPException(status_code=404, detail="Movie not found")

    movie = data.iloc[0]
    details = {"title": movie["title"]}
    if "id" in movie and pd.notna(movie["id"]):
        details["id"] = int(movie["id"])
        poster_url = await tmdb_client.get_poster_url(details["id"])
        if poster_url:
            details["poster"] = poster_url

    return details
