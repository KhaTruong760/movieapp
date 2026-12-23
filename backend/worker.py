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
from uuid import UUID

from arq import func
from arq.connections import RedisSettings

from app.config import settings
from app.db import SessionLocal
from app.models import ImportJob
from app.services.cache import MovieCache
from app.services.import_queue import PROCESS_IMPORT_TASK
from app.services.local_catalogue import CATALOGUE_CSV_PATH, LocalCatalogue
from app.services.tmdb import TmdbClient, TmdbRateLimiter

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

        # Step 4 goes here: match the rows after job.processed_rows in
        # batches of 100, save each batch to the user's library together
        # with the new processed_rows, then mark the job completed.
        return "running"
    finally:
        db.close()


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
