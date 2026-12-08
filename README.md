# movieapp
A Movie Website

## Running locally

- Copy `.env.example` to `.env` and fill in real values (the backend refuses to start if `DATABASE_URL`, `SECRET_KEY` or `TMDB_API_KEY` is missing).
- `docker compose up --build` starts Postgres, runs `alembic upgrade head` to create every table, then serves the API at `http://localhost:8000/api/v1` and the app at `http://localhost:3000`.
- For `npm run dev`, copy `frontend/.env.example` to `frontend/.env.local`.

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
