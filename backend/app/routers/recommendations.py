import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from app.dependencies import get_current_user, get_movie_cache, get_tmdb_client
from app.models import User
from app.services import recommender
from app.services.cache import MovieCache, get_poster_url_with_cache
from app.services.tmdb import TmdbClient

router = APIRouter()


async def add_posters(recommendations: list[dict], movie_cache: MovieCache, tmdb_client: TmdbClient):
    """Fetch the posters for all recommendations at the same time, not one after another.

    Each poster that is not cached needs a request to TMDB, which can take
    a few hundred milliseconds. One after another, five posters cost five
    of those waits. asyncio.gather starts all five requests and then waits
    for them together, so the whole thing takes about as long as the
    slowest single request.
    """
    recommendations_with_id = []
    poster_requests = []
    for recommendation in recommendations:
        if "id" in recommendation:
            recommendations_with_id.append(recommendation)
            poster_requests.append(
                get_poster_url_with_cache(movie_cache, tmdb_client, recommendation["id"])
            )

    # The results come back in the same order as poster_requests.
    # return_exceptions=True: if one poster fails in an unexpected way, the
    # error is returned in its place instead of failing the whole page.
    poster_results = await asyncio.gather(*poster_requests, return_exceptions=True)

    for recommendation, poster_result in zip(recommendations_with_id, poster_results):
        if isinstance(poster_result, Exception):
            print(f"Error fetching poster for movie {recommendation['id']}: {poster_result}")
            continue
        if poster_result:
            recommendation["poster"] = poster_result


@router.get("/recommendations")
async def recommend(
    movie: Optional[str] = None,
    current: User = Depends(get_current_user),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
    movie_cache: MovieCache = Depends(get_movie_cache),
):
    if recommender.movies_df is None or recommender.similarity is None:
        raise HTTPException(
            status_code=500,
            detail="Movie recommendation data not available. Please check if movies_list.pkl and similarity.pkl files exist.",
        )
    if not movie:
        raise HTTPException(status_code=400, detail="Movie parameter is required")

    print(f"Looking for movie: '{movie}'")
    matches = recommender.movies_df[recommender.movies_df["title"].str.lower() == movie.lower()]

    if matches.empty:
        matches = recommender.movies_df[
            recommender.movies_df["title"].str.lower().str.contains(movie.lower(), na=False)
        ]
        if matches.empty:
            available = recommender.movies_df["title"].tolist()[:10]
            return JSONResponse(
                {
                    "error": f'Movie "{movie}" not found in dataset',
                    "suggestion": "Try one of these available movies",
                    "available_movies": available,
                },
                status_code=404,
            )

    index = matches.index[0]
    print(f"Found movie at index: {index}")
    if index >= len(recommender.similarity):
        raise HTTPException(
            status_code=500, detail="Movie index out of bounds in similarity matrix"
        )

    scores = recommender.similarity[index]
    distance = sorted(list(enumerate(scores)), reverse=True, key=lambda x: x[1])

    recommendations = []
    for i in distance[1:6]:
        try:
            data = recommender.movies_df.iloc[i[0]]
            movie_id = data.get("id", None)
            rec = {
                "title": data["title"],
                "similarity_score": round(float(i[1]), 3),
            }
            if movie_id:
                rec["id"] = int(movie_id)
            recommendations.append(rec)
        except Exception as e:
            print(f"Error processing recommendation {i[0]}: {e}")
            continue

    await add_posters(recommendations, movie_cache, tmdb_client)

    return {
        "selected_movie": movie,
        "recommendations": recommendations,
        "user_id": current.id,
    }
