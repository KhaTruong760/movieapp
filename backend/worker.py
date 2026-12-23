"""The background worker: a second process that runs slow jobs off a Redis queue.

The API puts a job id on the queue (see app/services/import_queue.py) and
answers the user right away. This process waits on that queue, takes the
job and does the slow part. It is built from the same Docker image as the
API, only started with a different command:

    arq worker.WorkerSettings

(from the backend/ folder). arq reads the WorkerSettings class below to
learn which Redis to use, which job functions exist and how to run them.

What a job looks like in Redis while it moves through arq:

    queued      the job id is in the "arq:queue" sorted set
    running     still in "arq:queue", plus an "arq:in-progress:<id>" key
                that says "a worker has this one". The key expires by
                itself after the job timeout, so if the worker is killed
                in the middle, another worker can pick the job up again.
    finished    removed from "arq:queue". arq keeps a small result record
                for an hour, then Redis deletes it.

Postgres stays the source of truth: the job's status and progress live in
import_jobs, never in Redis.
"""

import logging
from datetime import date, datetime
from typing import Optional
from uuid import UUID

from arq import func
from arq.connections import RedisSettings
from sqlalchemy import func as sql_func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import ImportJob, ImportRow, Movie, MovieRating, Viewed
from app.services.cache import MOVIE_DETAILS_TTL, MovieCache, get_from_cache_or_tmdb, make_cache_key
from app.services.import_matcher import ImportMatcher, MatchResult
from app.services.import_queue import PROCESS_IMPORT_TASK
from app.services.local_catalogue import CATALOGUE_CSV_PATH, LocalCatalogue
from app.services.tmdb import TmdbClient, TmdbError, TmdbRateLimiter

# arq sets up logging for loggers whose names start with "arq" when the
# worker starts, so naming ours this way makes its lines show up too.
logger = logging.getLogger("arq.cinetrack")

# The longest one import may run before arq cancels it. 10,000 rows that
# all need a TMDB search, at the 40 requests a second the whole service
# shares, take about 4 minutes, so 15 minutes leaves plenty of room.
# This is also how long arq waits before handing the job of a killed
# worker to another worker (the in-progress key's lifetime).
IMPORT_JOB_TIMEOUT_SECONDS = 15 * 60

# How many times arq starts the same import, counting restarts after a
# crash or a worker shutdown. Errors inside a batch are retried by the job
# itself (step 5), so this only guards against a job that keeps crashing.
IMPORT_MAX_TRIES = 3

# How many jobs one worker runs at the same time. Imports share one TMDB
# allowance with the API, so running many at once would not make them
# faster, only slow down the website.
MAX_JOBS_AT_ONCE = 2

FINISHED_STATUSES = ("completed", "failed")

# Rows handled per transaction. One transaction per row would be slow, one
# for the whole file would hold locks for minutes and lose everything on a
# crash. After each batch, processed_rows is the checkpoint.
BATCH_SIZE = 100


async def startup(ctx: dict) -> None:
    """Runs once when the worker starts, like lifespan() in app/main.py.

    Everything a job needs is created here and stored in ctx, the
    dictionary arq passes to every job function.
    """
    ctx["session_factory"] = SessionLocal
    # The same Redis-backed rate limiter as the API, so imports and website
    # visitors together stay under TMDB's limit.
    ctx["tmdb_rate_limiter"] = TmdbRateLimiter.from_url(settings.REDIS_URL)
    ctx["tmdb_client"] = TmdbClient(
        api_key=settings.TMDB_API_KEY,
        rate_limiter=ctx["tmdb_rate_limiter"],
    )
    ctx["movie_cache"] = MovieCache.from_url(settings.REDIS_URL)
    ctx["local_catalogue"] = LocalCatalogue.from_csv_file(CATALOGUE_CSV_PATH)
    logger.info("Worker started")


async def shutdown(ctx: dict) -> None:
    await ctx["movie_cache"].close()
    await ctx["tmdb_client"].close()
    await ctx["tmdb_rate_limiter"].close()
    logger.info("Worker stopped")


async def process_import(ctx: dict, job_id_text: str) -> str:
    """Process one uploaded watch-history file.

    arq can deliver the same job more than once (for example after a
    crash), so this must be safe to run again. That is why it reads the
    job's state from Postgres first instead of assuming it is new.

    Returns a short note that arq stores as the job's result.
    """
    job_id = UUID(job_id_text)
    session_factory = ctx["session_factory"]
    db = session_factory()
    try:
        job = db.get(ImportJob, job_id)
        if job is None:
            # The job was deleted after it was queued. Nothing to do.
            logger.warning("Import job %s does not exist, skipping", job_id)
            return "missing"

        if job.status in FINISHED_STATUSES:
            # A repeat delivery of a job that already finished.
            logger.info("Import job %s is already %s, skipping", job_id, job.status)
            return "already finished"

        # "pending" for a new job, or still "running" if a previous worker
        # died in the middle. Either way, this worker takes it over.
        job.status = "running"
        db.commit()
        logger.info(
            "Import job %s running: %d of %d rows already processed",
            job_id,
            job.processed_rows,
            job.total_rows,
        )

        matcher = ImportMatcher(ctx["local_catalogue"], ctx["tmdb_client"], ctx["movie_cache"])
        while True:
            batch = load_next_batch(db, job)
            if len(batch) == 0:
                break
            await process_batch(db, job, batch, matcher, ctx)
            logger.info("Import job %s: %d of %d rows processed", job_id, job.processed_rows, job.total_rows)

        job.status = "completed"
        job.finished_at = datetime.now()
        db.commit()
        logger.info("Import job %s completed", job_id)
        return "completed"
    finally:
        db.close()


def load_next_batch(db: Session, job: ImportJob) -> list[ImportRow]:
    """The next BATCH_SIZE rows after the checkpoint, in file order.

    Because it starts after processed_rows, a worker that takes over a
    half-finished job skips every batch that was already saved.
    """
    return (
        db.query(ImportRow)
        .filter(ImportRow.job_id == job.id, ImportRow.row_no > job.processed_rows)
        .order_by(ImportRow.row_no)
        .limit(BATCH_SIZE)
        .all()
    )


async def process_batch(db: Session, job: ImportJob, batch: list[ImportRow], matcher: ImportMatcher, ctx: dict):
    """Match one batch of rows, then save everything about it in one transaction.

    The slow part (TMDB requests) happens first, before anything is
    written. The writes then happen together and are committed together
    with the new processed_rows. So after a crash, a batch is either fully
    saved and skipped next time, or not saved at all and done again.
    """
    # Step 1: decide what each row means. No writes yet.
    results_by_row_no = {}
    for row in batch:
        # Rows that failed or were skipped at upload time stay as they are.
        if row.status != "pending":
            continue
        results_by_row_no[row.row_no] = await matcher.match(row.raw_title, row.raw_year)

    # Step 2: collect the movies that need to exist in our movies table.
    matched_movies_by_id = {}
    local_movie_ids = set()
    for result in results_by_row_no.values():
        if result.status != "matched":
            continue
        movie_id = result.movie["id"]
        matched_movies_by_id[movie_id] = dict(result.movie)
        if result.from_local_catalogue:
            local_movie_ids.add(movie_id)

    await add_missing_posters(db, matched_movies_by_id, local_movie_ids, ctx)

    # Step 3: write everything, then commit once.
    save_movies(db, matched_movies_by_id.values())
    update_rows(batch, results_by_row_no)
    save_to_library(db, job.user_id, batch, results_by_row_no)

    last_row = batch[-1]
    job.processed_rows = last_row.row_no
    db.commit()


async def add_missing_posters(db: Session, movies_by_id: dict, local_movie_ids: set, ctx: dict):
    """The local catalogue has no posters. For local matches that are not in
    our movies table yet, ask TMDB (through the cache) for the details.

    If TMDB cannot answer, the movie is saved without a poster: we are sure
    of the match, so the row should not fail because of a missing picture.
    """
    if len(local_movie_ids) == 0:
        return

    existing_ids = set()
    for (movie_id,) in db.query(Movie.id).filter(Movie.id.in_(local_movie_ids)).all():
        existing_ids.add(movie_id)

    tmdb_client = ctx["tmdb_client"]
    movie_cache = ctx["movie_cache"]
    for movie_id in local_movie_ids:
        if movie_id in existing_ids:
            continue

        key = make_cache_key("movie", movie_id)

        async def fetch_from_tmdb():
            return await tmdb_client.get_movie(movie_id)

        try:
            details, cache_status = await get_from_cache_or_tmdb(movie_cache, key, MOVIE_DETAILS_TTL, fetch_from_tmdb)
        except TmdbError as error:
            logger.warning("No poster for movie %s, TMDB failed: %s", movie_id, error)
            continue
        movies_by_id[movie_id]["poster_path"] = details.get("poster_path")


def save_movies(db: Session, movies):
    """Make sure every matched movie has a row in movies (viewed and
    movie_ratings point at it).

    INSERT ... ON CONFLICT: a movie we already have is kept as it is,
    except that a missing poster is filled in if we now know one.
    """
    movie_values = []
    for movie in movies:
        movie_values.append(
            {
                "id": movie["id"],
                "title": movie["title"],
                "overview": movie.get("overview"),
                "poster_path": movie.get("poster_path"),
                "release_date": parse_release_date(movie.get("release_date")),
            }
        )
    if len(movie_values) == 0:
        return

    # Always insert in id order. If two imports save the same movies at
    # the same time, both lock them in the same order and cannot deadlock.
    movie_values.sort(key=get_id)

    statement = insert(Movie).values(movie_values)
    statement = statement.on_conflict_do_update(
        index_elements=[Movie.id],
        set_={"poster_path": sql_func.coalesce(Movie.poster_path, statement.excluded.poster_path)},
    )
    db.execute(statement)


def update_rows(batch: list[ImportRow], results_by_row_no: dict[int, MatchResult]):
    for row in batch:
        result = results_by_row_no.get(row.row_no)
        if result is None:
            continue

        row.status = result.status
        if result.status == "matched":
            row.tmdb_id = result.movie["id"]
        elif result.status == "ambiguous":
            row.candidates = result.candidates
        else:
            row.error_message = result.error_message


def save_to_library(db: Session, user_id: int, batch: list[ImportRow], results_by_row_no: dict[int, MatchResult]):
    """Add matched movies to the user's viewed list, and their ratings.

    Both use INSERT ... ON CONFLICT, so running a batch a second time
    (after a crash) changes nothing, and a movie the user already had is
    updated instead of causing an error.
    """
    viewed_movie_ids = set()
    rating_by_movie_id = {}
    for row in batch:
        result = results_by_row_no.get(row.row_no)
        if result is None or result.status != "matched":
            continue
        movie_id = result.movie["id"]
        viewed_movie_ids.add(movie_id)
        # A file can list the same movie twice (a diary with rewatches).
        # Postgres refuses to update one row twice in a single INSERT, so
        # keep only the last rating, which is the newest in the file.
        if row.raw_rating is not None:
            rating_by_movie_id[movie_id] = row.raw_rating

    if len(viewed_movie_ids) > 0:
        viewed_values = []
        for movie_id in sorted(viewed_movie_ids):
            viewed_values.append({"user_id": user_id, "movie_id": movie_id})
        # Already viewed: keep the original date it was added.
        statement = insert(Viewed).values(viewed_values).on_conflict_do_nothing()
        db.execute(statement)

    if len(rating_by_movie_id) > 0:
        rating_values = []
        for movie_id in sorted(rating_by_movie_id):
            rating_values.append({"user_id": user_id, "movie_id": movie_id, "rating": rating_by_movie_id[movie_id]})
        statement = insert(MovieRating).values(rating_values)
        # Already rated: the imported rating replaces the old one.
        statement = statement.on_conflict_do_update(
            index_elements=[MovieRating.user_id, MovieRating.movie_id],
            set_={"rating": statement.excluded.rating, "rated_at": sql_func.now()},
        )
        db.execute(statement)


def parse_release_date(release_date_text) -> Optional[date]:
    if not release_date_text:
        return None
    try:
        return datetime.strptime(release_date_text, "%Y-%m-%d").date()
    except ValueError:
        return None


def get_id(movie_values: dict) -> int:
    return movie_values["id"]


class WorkerSettings:
    """Read by the arq command line: arq worker.WorkerSettings"""

    # The name must equal PROCESS_IMPORT_TASK, the name the API queues jobs under.
    functions = [
        func(
            process_import,
            name=PROCESS_IMPORT_TASK,
            timeout=IMPORT_JOB_TIMEOUT_SECONDS,
            max_tries=IMPORT_MAX_TRIES,
        ),
    ]
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = MAX_JOBS_AT_ONCE
