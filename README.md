# movieapp

[![CI](https://github.com/KhaTruong760/movieapp/actions/workflows/ci.yml/badge.svg)](https://github.com/KhaTruong760/movieapp/actions/workflows/ci.yml)

A Movie Website

## Running locally

- Copy `.env.example` to `.env` and fill in real values (the backend refuses to start if `DATABASE_URL`, `SECRET_KEY` or `TMDB_API_KEY` or `TURNSTILE_SECRET_KEY` is missing).
- `docker compose up --build` starts Postgres, runs `alembic upgrade head` to create every table, then serves the API at `http://localhost:8000/api/v1` and the app at `http://localhost:3000`.
- For `npm run dev`, copy `frontend/.env.example` to `frontend/.env.local`.
- The browser never calls TMDB directly. The frontend uses the backend's `/api/v1/tmdb/{popular,now_playing,discover,search,movie/{id}}` routes, so the TMDB key only exists on the server. Calls to TMDB time out after 3 seconds and timeouts or 5xx errors are retried up to 3 attempts; if TMDB still fails the API returns `502`.
- TMDB answers are cached in Redis (the `redis` service in `docker-compose.yml`): lists for 10 minutes, searches for 1 hour, movie details for 24 hours, poster URLs for 7 days. Every `/tmdb/...` response has an `X-Cache: HIT` or `MISS` header. If Redis is down the API keeps working, uncached.
- Stale-while-revalidate: once a cached answer is past its TTL it is kept for one more day. During that day it is served immediately with `X-Cache: STALE` while a background task fetches a fresh copy, so if TMDB is down users still get the older data instead of an error.
- Circuit breaker: after 5 failed TMDB calls within 30 seconds, the API stops calling TMDB for 60 seconds and fails instantly (cached and stale data is still served). Then it lets calls through again: one success closes the breaker, one failure opens it for another 60 seconds. Look for `TMDB circuit breaker is OPEN` in the API logs.
- Local fallback: if TMDB fails and Redis has no copy either, the `/tmdb/...` routes answer from `backend/top10K-TMDB-movies.csv` plus the `movies` table, with `"degraded": true` in the body. Popular, now playing (newest in the CSV), genres, title search and movie details all keep working; posters only show for movies users have saved. These answers are never cached, so real data returns as soon as TMDB does. Only a movie id that neither source knows still gets a `502`.
- Outbound rate limit: every request to TMDB (retries included) first takes a token from one shared token bucket in Redis (key `tmdb:rate_limit`), so all API processes together stay under 40 requests per second, with bursts of up to 40. A request that would have to wait more than 2 seconds is not sent and is handled like a TMDB failure (cached copy, then local data). If Redis is down, requests go through unlimited.
- Watch-history import: `POST /api/v1/imports` takes a Letterboxd, IMDb or `title,year,rating` CSV (up to 5 MB / 10,000 rows) and answers `202 {job_id}`; uploading the same file again returns the existing job. The `worker` service (`arq worker.WorkerSettings`) matches rows in batches of 100 and adds them to the viewed list and ratings; a killed worker resumes from its checkpoint. List your imports, newest first, with `GET /api/v1/imports?limit=20&offset=0`. Follow a job with `GET /api/v1/imports/{job_id}` (progress, counts per row status), list rows with `GET /api/v1/imports/{job_id}/rows?status=ambiguous&limit=100&offset=0`, and pick the right movie for an ambiguous or failed row with `POST /api/v1/imports/{job_id}/rows/{row_no}/resolve {"tmdb_id": 550}`. In the app, the **Import** page (`/import`) does all of this: drop a file, watch the progress bar, and pick the right movie for each ambiguous row.
- `/recommendations` fetches the five posters concurrently with `asyncio.gather`, so the response takes about as long as the slowest poster instead of all five added together.
- Only origins listed in `CORS_ORIGINS` may call the API with cookies (default: `http://localhost:5173` and `http://localhost:3000`). `/login` and `/register` are limited to 5 requests per minute per IP and return `429` after that.
- `/register` requires a Cloudflare Turnstile CAPTCHA. `.env.example` ships Cloudflare's always-pass test keys for development; for production create a widget in the Cloudflare dashboard (Turnstile > Add widget) and set `TURNSTILE_SECRET_KEY` and `TURNSTILE_SITE_KEY` (or `VITE_TURNSTILE_SITE_KEY` in `frontend/.env.local` for `npm run dev`).

## Running tests

The backend tests run against a real, throwaway Postgres container, so Docker must be running.

```bash
cd backend
pip install -r requirements.txt -r requirements-dev.txt
ruff check .
pytest
```

- Tests never touch your `.env`, your dev database, TMDB or Cloudflare: `tests/conftest.py` sets its own config and replaces outside services with fakes.
- GitHub Actions (`.github/workflows/ci.yml`) runs `ruff check`, `pytest` and a `docker build` of both images on every push and pull request.

## Regenerating pickle files

The recommender needs `backend/movies_list.pkl` and `backend/similarity.pkl`.
These are derived artifacts and not committed (see `.gitignore`). To build them:

```bash
cd backend
jupyter nbconvert --to notebook --execute recommender.ipynb --output recommender.executed.ipynb
```

Or open `backend/recommender.ipynb` and run all cells. The last cells call
`pickle.dump(...)` into `movies_list.pkl` and `similarity.pkl` using
`top10K-TMDB-movies.csv` as input.
