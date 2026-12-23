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

When things go wrong (see process_import):

    a short TMDB hiccup     the batch is tried again, up to 3 more times,
                            waiting a little longer each time
    a longer TMDB outage    the job pauses (nothing is marked failed) and
                            arq runs it again a couple of minutes later,
                            continuing from the checkpoint
    one broken row          the batch is redone one row at a time, so only
                            the broken row is marked failed and the other
                            99 are saved
    the worker is killed    the next worker to start queues every
                            unfinished job again and continues from the
                            checkpoint. A Postgres lock makes sure two
                            workers never run the same import at once.
"""

import asyncio
import logging
import random
from datetime import date, datetime
from typing import Optional
from uuid import UUID

from arq import Retry, func
from arq.connections import RedisSettings
from redis.exceptions import RedisError
from sqlalchemy import Connection, text
from sqlalchemy import func as sql_func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal, engine
from app.models import ImportJob, ImportRow, Movie, MovieRating, Viewed
from app.services.cache import MOVIE_DETAILS_TTL, MovieCache, get_from_cache_or_tmdb, make_cache_key
from app.services.import_matcher import ImportMatcher, MatchResult
from app.services.import_queue import PROCESS_IMPORT_TASK, ImportQueue
from app.services.local_catalogue import CATALOGUE_CSV_PATH, LocalCatalogue
from app.services.tmdb import TmdbClient, TmdbError, TmdbRateLimiter

# arq sets up logging for loggers whose names start with "arq" when the
# worker starts, so naming ours this way makes its lines show up too.
logger = logging.getLogger("arq.cinetrack")

# The longest one import may run before arq cancels it. 10,000 rows that
# all need a TMDB search, at the 40 requests a second the whole service
# shares, take about 4 minutes, so 15 minutes leaves plenty of room.
# A killed worker does not have to wait for this to run out: the next
# worker to start queues unfinished jobs again (requeue_unfinished_imports).
IMPORT_JOB_TIMEOUT_SECONDS = 15 * 60

# How many times arq may start the same import: the first run, plus one
# for every pause during a TMDB outage (and every restart after a worker
# shutdown). With the pause below, an import waits out about 10 minutes
# of outage before it gives up.
IMPORT_MAX_TRIES = 5

# How long a paused import waits before arq runs it again. Longer than the
# TMDB circuit breaker stays open (60 s), so the breaker has had a chance
# to let requests through again.
PAUSE_SECONDS = 2 * 60

# How long to wait before each new try of a failed batch: 3 retries.
# A random extra (jitter) is added so several workers do not all retry
# at the same moment.
BATCH_RETRY_DELAYS_SECONDS = [2, 5, 15]

# Errors that mean "something outside is broken right now", not "this
# row is bad". They are worth waiting out, and never a reason to mark a
# row as failed: the same row will work once TMDB, Redis or Postgres is back.
TEMPORARY_ERRORS = (TmdbError, RedisError, OperationalError)

ROW_FAILED_MESSAGE = "This row could not be imported because of an unexpected error."
JOB_FAILED_MESSAGE = "The movie service was unavailable for too long. Please try the import again later."

# How many jobs one worker runs at the same time. Imports share one TMDB
# allowance with the API, so running many at once would not make them
# faster, only slow down the website.
MAX_JOBS_AT_ONCE = 2

FINISHED_STATUSES = ("completed", "failed")
UNFINISHED_STATUSES = ("pending", "running")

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
    ctx["database_engine"] = engine
    # The same Redis-backed rate limiter as the API, so imports and website
    # visitors together stay under TMDB's limit.
    ctx["tmdb_rate_limiter"] = TmdbRateLimiter.from_url(settings.REDIS_URL)
    ctx["tmdb_client"] = TmdbClient(
        api_key=settings.TMDB_API_KEY,
        rate_limiter=ctx["tmdb_rate_limiter"],
    )
    ctx["movie_cache"] = MovieCache.from_url(settings.REDIS_URL)
    ctx["local_catalogue"] = LocalCatalogue.from_csv_file(CATALOGUE_CSV_PATH)

    # arq puts its own Redis connection in ctx["redis"] before startup runs.
    import_queue = ImportQueue(ctx["redis"])
    await requeue_unfinished_imports(SessionLocal, import_queue)
    logger.info("Worker started")


async def shutdown(ctx: dict) -> None:
    await ctx["movie_cache"].close()
    await ctx["tmdb_client"].close()
    await ctx["tmdb_rate_limiter"].close()
    logger.info("Worker stopped")


async def requeue_unfinished_imports(session_factory, import_queue: ImportQueue) -> None:
    """Queue every import that is not finished, so it continues right away.

    Needed after a worker is killed (power cut, out of memory, "docker
    compose kill"): arq would only hand that job out again once its
    in-progress key expires, up to IMPORT_JOB_TIMEOUT_SECONDS later.

    Queueing a job that is in fact still running elsewhere, or already
    queued, is harmless: process_import takes a lock and checks the status
    before doing anything.
    """
    db = session_factory()
    try:
        unfinished_jobs = db.query(ImportJob).filter(ImportJob.status.in_(UNFINISHED_STATUSES)).all()
        for job in unfinished_jobs:
            logger.info("Queueing unfinished import job %s again", job.id)
            await import_queue.enqueue_import_after_restart(job.id)
    finally:
        db.close()


async def process_import(ctx: dict, job_id_text: str) -> str:
    """Process one uploaded watch-history file.

    arq can deliver the same job more than once (after a crash, or when
    requeue_unfinished_imports queues it again), so this must be safe to
    run again. That is why it takes a lock and reads the job's state from
    Postgres first instead of assuming it is new.

    Returns a short note that arq stores as the job's result.
    """
    job_id = UUID(job_id_text)

    # A separate connection that only holds the lock, for as long as this
    # function runs. If the worker process dies, Postgres closes the
    # connection and the lock is released with it.
    lock_connection = ctx["database_engine"].connect()
    try:
        if not try_to_lock_job(lock_connection, job_id):
            logger.info("Import job %s is already running in another worker, skipping", job_id)
            return "already running elsewhere"
        try:
            return await run_import(ctx, job_id)
        finally:
            unlock_job(lock_connection, job_id)
    finally:
        lock_connection.close()


def try_to_lock_job(lock_connection: Connection, job_id: UUID) -> bool:
    """Take a Postgres advisory lock for this job, or return False if someone has it.

    An advisory lock is just a number that one connection at a time can
    hold. hashtextextended turns the job id into that number.
    """
    result = lock_connection.execute(
        text("SELECT pg_try_advisory_lock(hashtextextended(:job_id, 0))"),
        {"job_id": str(job_id)},
    )
    got_the_lock = result.scalar()
    lock_connection.commit()
    return got_the_lock


def unlock_job(lock_connection: Connection, job_id: UUID) -> None:
    # Must be done by hand: closing the connection only returns it to the
    # pool, where a lock would stay held.
    lock_connection.execute(
        text("SELECT pg_advisory_unlock(hashtextextended(:job_id, 0))"),
        {"job_id": str(job_id)},
    )
    lock_connection.commit()


async def run_import(ctx: dict, job_id: UUID) -> str:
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
        # died in the middle or the job was paused. Either way, carry on.
        job.status = "running"
        db.commit()
        logger.info(
            "Import job %s running: %d of %d rows already processed",
            job_id,
            job.processed_rows,
            job.total_rows,
        )

        matcher = ImportMatcher(ctx["local_catalogue"], ctx["tmdb_client"], ctx["movie_cache"])
        try:
            while True:
                batch = load_next_batch(db, job)
                if len(batch) == 0:
                    break
                await process_batch_with_retries(db, job, batch, matcher, ctx)
                logger.info("Import job %s: %d of %d rows processed", job_id, job.processed_rows, job.total_rows)
        except TEMPORARY_ERRORS as error:
            return pause_or_give_up(db, job, ctx, error)

        job.status = "completed"
        job.finished_at = datetime.now()
        db.commit()
        logger.info("Import job %s completed", job_id)
        return "completed"
    finally:
        db.close()


async def process_batch_with_retries(
    db: Session, job: ImportJob, batch: list[ImportRow], matcher: ImportMatcher, ctx: dict
):
    """Process one batch, trying again a few times if it fails.

    If it still fails after the last retry:
      - with a temporary error (TMDB down...), the error goes up and the
        whole job pauses. No row is marked failed.
      - with any other error, one of the rows is probably the problem, so
        the batch is redone one row at a time to find it.
    """
    number_of_tries = len(BATCH_RETRY_DELAYS_SECONDS) + 1
    for try_number in range(1, number_of_tries + 1):
        try:
            await process_batch(db, job, batch, matcher, ctx)
            return
        except Exception as error:
            # Throw away everything this try wrote but did not commit.
            db.rollback()
            last_error = error
            logger.warning(
                "Import job %s: batch from row %d failed (try %d of %d): %r",
                job.id,
                batch[0].row_no,
                try_number,
                number_of_tries,
                error,
            )
            if try_number < number_of_tries:
                await asyncio.sleep(retry_delay(try_number))

    if isinstance(last_error, TEMPORARY_ERRORS):
        raise last_error

    await process_rows_one_at_a_time(db, job, batch, matcher, ctx)


def retry_delay(try_number: int) -> float:
    base_delay = BATCH_RETRY_DELAYS_SECONDS[try_number - 1]
    jitter = random.uniform(0, base_delay / 2)
    return base_delay + jitter


async def process_rows_one_at_a_time(
    db: Session, job: ImportJob, batch: list[ImportRow], matcher: ImportMatcher, ctx: dict
):
    """Redo a batch row by row, so one broken row cannot block the others.

    Each row is its own small batch (and its own transaction). A row that
    fails is marked failed, with the checkpoint moved past it, and the
    next row carries on. This is the "poison message" rule: record the
    failure where the user can see it, and move on.
    """
    # Work from row numbers and load each row fresh: after a rollback,
    # the row objects in the batch hold out-of-date values.
    row_numbers = []
    for row in batch:
        row_numbers.append(row.row_no)

    for row_no in row_numbers:
        row = db.get(ImportRow, (job.id, row_no))
        try:
            await process_batch(db, job, [row], matcher, ctx)
        except TEMPORARY_ERRORS:
            # Not this row's fault. Let the whole job pause instead.
            db.rollback()
            raise
        except Exception:
            db.rollback()
            logger.exception("Import job %s: row %d failed and is skipped", job.id, row_no)
            row = db.get(ImportRow, (job.id, row_no))
            row.status = "failed"
            row.error_message = ROW_FAILED_MESSAGE
            job.processed_rows = row_no
            db.commit()


def pause_or_give_up(db: Session, job: ImportJob, ctx: dict, error: Exception) -> str:
    """Called when TMDB (or Redis, or Postgres) stayed broken through every batch retry.

    Every batch saved so far stays saved. Normally the job just pauses: arq
    runs it again after PAUSE_SECONDS and it continues from the checkpoint.
    After IMPORT_MAX_TRIES runs the job is marked failed, so the user is
    not left watching a progress bar that never moves.
    """
    db.rollback()
    # arq counts the runs of each job and passes the number in ctx.
    try_number = ctx.get("job_try", 1)
    if try_number < IMPORT_MAX_TRIES:
        logger.warning(
            "Import job %s paused at row %d (run %d of %d), trying again in %d s: %r",
            job.id,
            job.processed_rows,
            try_number,
            IMPORT_MAX_TRIES,
            PAUSE_SECONDS,
            error,
        )
        raise Retry(defer=PAUSE_SECONDS)

    logger.error("Import job %s failed after %d runs: %r", job.id, try_number, error)
    job.status = "failed"
    job.error_message = JOB_FAILED_MESSAGE
    job.finished_at = datetime.now()
    db.commit()
    return "failed"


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
