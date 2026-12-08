from datetime import datetime
from typing import Optional

import requests

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Movie


def fetch_movie(movie_id: int) -> Optional[dict]:
    url = f"https://api.themoviedb.org/3/movie/{movie_id}?api_key={settings.TMDB_API_KEY}"
    resp = requests.get(url)
    if resp.status_code == 200:
        return resp.json()
    return None


def fetch_poster(movie_id: int) -> Optional[str]:
    try:
        url = f"https://api.themoviedb.org/3/movie/{movie_id}?api_key={settings.TMDB_API_KEY}&language=en-US"
        resp = requests.get(url)
        if resp.status_code == 200:
            poster_path = resp.json().get("poster_path")
            if poster_path:
                return f"https://image.tmdb.org/t/p/w500{poster_path}"
        return None
    except Exception as e:
        print(f"Error fetching poster for movie {movie_id}: {e}")
        return None


def get_or_create_movie(db: Session, movie_id: int) -> Optional[Movie]:
    movie = db.get(Movie, movie_id)
    if movie:
        return movie
    data = fetch_movie(movie_id)
    if not data:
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
