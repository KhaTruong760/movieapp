from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.rate_limit import limiter
from app.routers import auth, imports, library, movies, recommendations, tmdb
from app.services import recommender
from app.services.cache import MovieCache
from app.services.import_queue import ImportQueue
from app.services.local_catalogue import CATALOGUE_CSV_PATH, LocalCatalogue
from app.services.tmdb import TmdbClient, TmdbError, TmdbNotFoundError, TmdbRateLimiter

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: load the expensive recommender data once, and create the one
    # TMDB client and the one Redis cache that every request shares.
    recommender.load_recommender_data()
    # One rate limiter, whose bucket lives in Redis, so that every API
    # process (and later the import worker) shares one TMDB allowance.
    app.state.tmdb_rate_limiter = TmdbRateLimiter.from_url(settings.REDIS_URL)
    app.state.tmdb_client = TmdbClient(
        api_key=settings.TMDB_API_KEY,
        rate_limiter=app.state.tmdb_rate_limiter,
    )
    # This does not connect yet: redis-py connects on the first command.
    # So the app still starts when Redis is down, it just runs uncached.
    app.state.movie_cache = MovieCache.from_url(settings.REDIS_URL)
    # The queue that hands uploaded imports to the background worker.
    app.state.import_queue = ImportQueue.from_url(settings.REDIS_URL)
    # Our own copy of 10,000 movies, used only when TMDB and Redis both
    # have no answer (see app/services/local_catalogue.py).
    app.state.local_catalogue = LocalCatalogue.from_csv_file(CATALOGUE_CSV_PATH)
    yield
    # Shutdown: release them.
    await app.state.movie_cache.close()
    await app.state.import_queue.close()
    await app.state.tmdb_client.close()
    await app.state.tmdb_rate_limiter.close()
    recommender.unload_recommender_data()


# Return {"error": "..."} instead of FastAPI's default {"detail": "..."} so
# the existing frontend error handling continues to work.
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "Invalid request payload"}, status_code=400)


# Any endpoint can let a TMDB error bubble up; these turn it into a response.
# FastAPI picks the most specific handler, so a TmdbNotFoundError uses the
# 404 handler even though it is also a TmdbError.
async def tmdb_not_found_handler(request: Request, exc: TmdbNotFoundError):
    return JSONResponse({"error": "Movie not found"}, status_code=404)


async def tmdb_error_handler(request: Request, exc: TmdbError):
    # 502 Bad Gateway means "the server we depend on failed", which tells
    # the frontend the problem is not in its request.
    print(f"TMDB error: {exc}")
    return JSONResponse({"error": "Movie service is unavailable, please try again"}, status_code=502)


def create_app() -> FastAPI:
    app = FastAPI(lifespan=lifespan)

    # The limiter must be stored on app.state so slowapi can find it.
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.SECRET_KEY,
        same_site="lax",
        https_only=settings.SESSION_HTTPS_ONLY,
    )

    # Only the origins listed in settings may call the API with cookies.
    # Requests from any other origin get no CORS headers, so the browser
    # will not let that page read the response.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.get_cors_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
        # X-Cache is listed so frontend code may read it too (the network
        # tab shows it either way).
        expose_headers=["Content-Type", "Authorization", "X-Cache"],
    )

    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(TmdbNotFoundError, tmdb_not_found_handler)
    app.add_exception_handler(TmdbError, tmdb_error_handler)

    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(library.router, prefix=API_PREFIX)
    app.include_router(recommendations.router, prefix=API_PREFIX)
    app.include_router(movies.router, prefix=API_PREFIX)
    app.include_router(tmdb.router, prefix=API_PREFIX)
    app.include_router(imports.router, prefix=API_PREFIX)

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
