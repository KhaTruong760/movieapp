"""Tests for the background worker (backend/worker.py).

These call the job function directly, the same way arq would, with a ctx
dictionary that points at the test database and the fake TMDB and Redis.
No real Redis or arq process runs.

The local catalogue fixture has Fight Club (550), The Matrix (603) and
Toy Story (862). The fake TMDB knows details for 550 and 603 only.
"""

from uuid import uuid4

import pytest

import worker
from app.models import ImportJob, ImportRow, Movie, MovieRating, User, Viewed
from app.services.import_queue import PROCESS_IMPORT_TASK
from arq import Retry
from sqlalchemy import text

from app.services.tmdb import TmdbError

SOLARIS_1972 = {"id": 593, "title": "Solaris", "release_date": "1972-02-05", "poster_path": "/solaris72.jpg"}
SOLARIS_2002 = {"id": 2103, "title": "Solaris", "release_date": "2002-11-27", "poster_path": "/solaris02.jpg"}


@pytest.fixture
def worker_ctx(session_factory, database_engine, local_catalogue, fake_tmdb_client, movie_cache):
    # The same things startup() puts in ctx, but the test versions.
    # job_try is what arq adds: which run of this job this is.
    return {
        "session_factory": session_factory,
        "database_engine": database_engine,
        "local_catalogue": local_catalogue,
        "tmdb_client": fake_tmdb_client,
        "movie_cache": movie_cache,
        "job_try": 1,
    }


@pytest.fixture(autouse=True)
def no_waiting_between_retries(monkeypatch):
    """Retry right away in tests instead of waiting seconds between tries."""
    monkeypatch.setattr(worker, "BATCH_RETRY_DELAYS_SECONDS", [0, 0, 0])


@pytest.fixture
def user(db_session):
    new_user = User(username="bob", email="bob@example.com", password="not-a-real-hash")
    db_session.add(new_user)
    db_session.commit()
    return new_user


def make_job(db_session, user, rows):
    """Save a job with the given rows: a list of (title, year, rating) tuples."""
    job = ImportJob(user_id=user.id, source_format="generic", file_sha256=uuid4().hex * 2, total_rows=len(rows))
    row_no = 1
    for title, year, rating in rows:
        job.rows.append(ImportRow(row_no=row_no, raw_title=title, raw_year=year, raw_rating=rating))
        row_no = row_no + 1
    db_session.add(job)
    db_session.commit()
    return job


def get_rows(db_session, job):
    db_session.expire_all()
    return db_session.query(ImportRow).filter_by(job_id=job.id).order_by(ImportRow.row_no).all()


def get_rating(db_session, user, movie_id):
    rating_row = db_session.get(MovieRating, (user.id, movie_id))
    if rating_row is None:
        return None
    return rating_row.rating


# --- Taking the job ---------------------------------------------------------


def test_worker_registers_the_name_the_api_queues():
    registered_names = []
    for function in worker.WorkerSettings.functions:
        registered_names.append(function.name)

    assert PROCESS_IMPORT_TASK in registered_names


async def test_finished_job_is_left_alone(worker_ctx, db_session, user):
    job = make_job(db_session, user, [("Fight Club", 1999, 5)])
    job.status = "completed"
    job.processed_rows = 1
    db_session.commit()

    result = await worker.process_import(worker_ctx, str(job.id))

    assert result == "already finished"
    assert db_session.query(Viewed).count() == 0


async def test_missing_job_is_skipped(worker_ctx):
    result = await worker.process_import(worker_ctx, str(uuid4()))

    assert result == "missing"


# --- A full import ----------------------------------------------------------


async def test_import_adds_viewed_movies_and_ratings(worker_ctx, db_session, user):
    job = make_job(db_session, user, [("Fight Club", 1999, 5), ("The Matrix", 1999, None)])

    result = await worker.process_import(worker_ctx, str(job.id))

    assert result == "completed"
    db_session.refresh(job)
    assert job.status == "completed"
    assert job.processed_rows == 2
    assert job.finished_at is not None

    rows = get_rows(db_session, job)
    assert rows[0].status == "matched"
    assert rows[0].tmdb_id == 550

    assert db_session.get(Viewed, (user.id, 550)) is not None
    assert db_session.get(Viewed, (user.id, 603)) is not None
    assert get_rating(db_session, user, 550) == 5
    # Watched but not rated: viewed, no rating.
    assert get_rating(db_session, user, 603) is None


async def test_local_match_gets_its_poster_from_tmdb(worker_ctx, db_session, user):
    job = make_job(db_session, user, [("Fight Club", 1999, None)])

    await worker.process_import(worker_ctx, str(job.id))

    assert db_session.get(Movie, 550).poster_path == "/fight-club.jpg"


async def test_local_match_is_saved_even_if_tmdb_has_no_details(worker_ctx, db_session, user):
    # The fake TMDB does not know Toy Story's details.
    job = make_job(db_session, user, [("Toy Story", 1995, 4)])

    await worker.process_import(worker_ctx, str(job.id))

    movie = db_session.get(Movie, 862)
    assert movie.title == "Toy Story"
    assert movie.poster_path is None
    assert get_rating(db_session, user, 862) == 4


async def test_search_match_is_saved_with_its_poster(worker_ctx, db_session, user, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["solaris"] = [SOLARIS_1972, SOLARIS_2002]
    job = make_job(db_session, user, [("Solaris", 2002, 3)])

    await worker.process_import(worker_ctx, str(job.id))

    assert db_session.get(Movie, 2103).poster_path == "/solaris02.jpg"
    assert get_rating(db_session, user, 2103) == 3


async def test_ambiguous_row_keeps_candidates_and_is_not_added(worker_ctx, db_session, user, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["solaris"] = [SOLARIS_1972, SOLARIS_2002]
    job = make_job(db_session, user, [("Solaris", None, 4)])

    await worker.process_import(worker_ctx, str(job.id))

    row = get_rows(db_session, job)[0]
    assert row.status == "ambiguous"
    assert len(row.candidates) == 2
    assert row.tmdb_id is None
    assert db_session.query(Viewed).count() == 0


async def test_rows_that_failed_at_upload_are_left_alone(worker_ctx, db_session, user):
    job = make_job(db_session, user, [("Fight Club", 1999, None)])
    row = get_rows(db_session, job)[0]
    row.status = "failed"
    row.error_message = "'abc' is not a valid year."
    db_session.commit()

    await worker.process_import(worker_ctx, str(job.id))

    row = get_rows(db_session, job)[0]
    assert row.status == "failed"
    assert db_session.query(Viewed).count() == 0


async def test_same_movie_twice_in_a_file_keeps_the_last_rating(worker_ctx, db_session, user):
    job = make_job(db_session, user, [("Fight Club", 1999, 2), ("Fight Club", 1999, 5)])

    await worker.process_import(worker_ctx, str(job.id))

    assert get_rating(db_session, user, 550) == 5
    assert db_session.query(Viewed).count() == 1


async def test_imported_rating_replaces_an_existing_one(worker_ctx, db_session, user):
    db_session.add(Movie(id=550, title="Fight Club"))
    db_session.add(Viewed(user_id=user.id, movie_id=550))
    db_session.add(MovieRating(user_id=user.id, movie_id=550, rating=1))
    db_session.commit()
    job = make_job(db_session, user, [("Fight Club", 1999, 4)])

    await worker.process_import(worker_ctx, str(job.id))

    assert get_rating(db_session, user, 550) == 4
    assert db_session.query(Viewed).count() == 1


# --- Batches, checkpoints and running again ---------------------------------


async def test_rows_are_processed_in_batches(worker_ctx, db_session, user, monkeypatch):
    monkeypatch.setattr(worker, "BATCH_SIZE", 2)
    job = make_job(
        db_session,
        user,
        [("Fight Club", 1999, 5), ("The Matrix", 1999, 4), ("Toy Story", 1995, 3)],
    )

    await worker.process_import(worker_ctx, str(job.id))

    db_session.refresh(job)
    assert job.processed_rows == 3
    assert db_session.query(Viewed).count() == 3


async def test_takeover_continues_after_the_checkpoint(worker_ctx, db_session, user):
    job = make_job(db_session, user, [("Fight Club", 1999, 5), ("The Matrix", 1999, 4)])
    # A previous worker saved row 1, then died.
    job.status = "running"
    job.processed_rows = 1
    db_session.commit()

    await worker.process_import(worker_ctx, str(job.id))

    rows = get_rows(db_session, job)
    # Row 1 is behind the checkpoint, so this worker did not look at it.
    assert rows[0].status == "pending"
    assert rows[1].status == "matched"
    assert db_session.get(Viewed, (user.id, 550)) is None
    assert db_session.get(Viewed, (user.id, 603)) is not None


async def test_running_the_same_rows_twice_changes_nothing(worker_ctx, db_session, user):
    job = make_job(db_session, user, [("Fight Club", 1999, 5), ("The Matrix", 1999, 4)])
    await worker.process_import(worker_ctx, str(job.id))

    # Pretend the checkpoint was lost and every row is redone.
    job.status = "running"
    job.processed_rows = 0
    for row in get_rows(db_session, job):
        row.status = "pending"
    db_session.commit()
    await worker.process_import(worker_ctx, str(job.id))

    assert db_session.query(Viewed).count() == 2
    assert db_session.query(MovieRating).count() == 2
    assert db_session.query(Movie).count() == 2


async def test_failed_batch_saves_nothing(worker_ctx, db_session, user, fake_tmdb_client):
    # Row 1 matches locally, row 2 needs TMDB, which is down.
    job = make_job(db_session, user, [("Fight Club", 1999, 5), ("Solaris", 2002, 3)])
    fake_tmdb_client.is_down = True

    with pytest.raises(Retry):
        await worker.process_import(worker_ctx, str(job.id))

    db_session.refresh(job)
    assert job.processed_rows == 0
    rows = get_rows(db_session, job)
    assert rows[0].status == "pending"
    assert db_session.query(Viewed).count() == 0


# --- Step 5: retries, broken rows, outages, crashes -------------------------


class FlakyTmdbSearch:
    """Wraps the fake TMDB's search so its first few calls fail."""

    def __init__(self, fake_tmdb_client, failures_before_working):
        self.real_search = fake_tmdb_client.search
        self.failures_left = failures_before_working

    async def search(self, query, page=1):
        if self.failures_left > 0:
            self.failures_left = self.failures_left - 1
            raise TmdbError("pretend TMDB timed out")
        return await self.real_search(query, page)


async def test_batch_is_retried_after_a_short_tmdb_hiccup(worker_ctx, db_session, user, fake_tmdb_client):
    fake_tmdb_client.search_results_by_query["solaris"] = [SOLARIS_1972, SOLARIS_2002]
    flaky = FlakyTmdbSearch(fake_tmdb_client, failures_before_working=2)
    fake_tmdb_client.search = flaky.search
    job = make_job(db_session, user, [("Fight Club", 1999, 5), ("Solaris", 2002, 3)])

    result = await worker.process_import(worker_ctx, str(job.id))

    assert result == "completed"
    rows = get_rows(db_session, job)
    assert rows[0].status == "matched"
    assert rows[1].status == "matched"
    # Fight Club was in the batch that failed twice, and is still saved once.
    assert db_session.query(Viewed).count() == 2


async def test_broken_row_is_marked_failed_and_the_rest_are_saved(worker_ctx, db_session, user, fake_tmdb_client):
    # TMDB answers with a title too long for movies.title (255 characters),
    # so saving this one movie fails every time. A real "poison" row.
    long_title = "A" * 300
    fake_tmdb_client.search_results_by_query[long_title.lower()] = [
        {"id": 4242, "title": long_title, "release_date": "2001-01-01"}
    ]
    job = make_job(db_session, user, [("Fight Club", 1999, 5), (long_title, 2001, 3), ("The Matrix", 1999, 4)])

    result = await worker.process_import(worker_ctx, str(job.id))

    assert result == "completed"
    rows = get_rows(db_session, job)
    assert rows[0].status == "matched"
    assert rows[1].status == "failed"
    assert rows[1].error_message == worker.ROW_FAILED_MESSAGE
    assert rows[2].status == "matched"
    assert db_session.query(Viewed).count() == 2


async def test_long_outage_pauses_the_job_without_failing_rows(worker_ctx, db_session, user, fake_tmdb_client):
    job = make_job(db_session, user, [("Solaris", 2002, 3)])
    fake_tmdb_client.is_down = True

    with pytest.raises(Retry):
        await worker.process_import(worker_ctx, str(job.id))

    db_session.refresh(job)
    assert job.status == "running"
    assert get_rows(db_session, job)[0].status == "pending"


async def test_paused_job_continues_when_tmdb_is_back(worker_ctx, db_session, user, fake_tmdb_client, monkeypatch):
    monkeypatch.setattr(worker, "BATCH_SIZE", 1)
    fake_tmdb_client.search_results_by_query["solaris"] = [SOLARIS_1972, SOLARIS_2002]
    job = make_job(db_session, user, [("Fight Club", 1999, 5), ("Solaris", 2002, 3)])

    # Fight Club matches locally and is saved, then TMDB goes down for Solaris.
    fake_tmdb_client.is_down = True
    with pytest.raises(Retry):
        await worker.process_import(worker_ctx, str(job.id))
    db_session.refresh(job)
    assert job.processed_rows == 1

    # arq runs the job again later.
    fake_tmdb_client.is_down = False
    worker_ctx["job_try"] = 2
    result = await worker.process_import(worker_ctx, str(job.id))

    assert result == "completed"
    assert db_session.query(Viewed).count() == 2


async def test_job_fails_after_the_last_run(worker_ctx, db_session, user, fake_tmdb_client):
    job = make_job(db_session, user, [("Solaris", 2002, 3)])
    fake_tmdb_client.is_down = True
    worker_ctx["job_try"] = worker.IMPORT_MAX_TRIES

    result = await worker.process_import(worker_ctx, str(job.id))

    assert result == "failed"
    db_session.refresh(job)
    assert job.status == "failed"
    assert job.error_message == worker.JOB_FAILED_MESSAGE
    assert job.finished_at is not None


class WorkerKilled(BaseException):
    """Stands in for the process dying. A BaseException, like a real
    cancellation, so the worker's "except Exception" retry code cannot
    catch it and carry on."""


async def test_killed_worker_mid_job_then_restarted_gives_no_duplicates(
    worker_ctx, db_session, user, fake_tmdb_client, monkeypatch
):
    """The roadmap's "docker compose kill worker mid-job" check, as a test."""
    monkeypatch.setattr(worker, "BATCH_SIZE", 2)
    job = make_job(
        db_session,
        user,
        [
            ("Fight Club", 1999, 5),
            ("The Matrix", 1999, 4),
            ("Toy Story", 1995, 3),
            ("Fight Club", 1999, 2),
            ("The Matrix", 1999, 1),
        ],
    )

    # Let the first batch commit, then "kill" the worker in the middle of
    # the second batch, after its rows were written but before the commit.
    real_save_to_library = worker.save_to_library
    calls = []

    def save_then_die(db, user_id, batch, results_by_row_no):
        calls.append(1)
        real_save_to_library(db, user_id, batch, results_by_row_no)
        if len(calls) == 2:
            raise WorkerKilled()

    monkeypatch.setattr(worker, "save_to_library", save_then_die)
    with pytest.raises(WorkerKilled):
        await worker.process_import(worker_ctx, str(job.id))

    db_session.refresh(job)
    assert job.status == "running"
    assert job.processed_rows == 2

    # A new worker starts and picks the job up again.
    monkeypatch.setattr(worker, "save_to_library", real_save_to_library)
    result = await worker.process_import(worker_ctx, str(job.id))

    assert result == "completed"
    db_session.refresh(job)
    assert job.processed_rows == 5
    assert db_session.query(Viewed).filter_by(user_id=user.id).count() == 3
    assert db_session.query(MovieRating).filter_by(user_id=user.id).count() == 3
    # The later rows in the file win.
    assert get_rating(db_session, user, 550) == 2
    assert get_rating(db_session, user, 603) == 1


async def test_job_locked_by_another_worker_is_skipped(worker_ctx, db_session, user, database_engine):
    job = make_job(db_session, user, [("Fight Club", 1999, 5)])

    with database_engine.connect() as other_worker_connection:
        assert worker.try_to_lock_job(other_worker_connection, job.id)

        result = await worker.process_import(worker_ctx, str(job.id))

        assert result == "already running elsewhere"
        worker.unlock_job(other_worker_connection, job.id)

    db_session.refresh(job)
    assert job.status == "pending"




async def test_startup_queues_unfinished_jobs_again(session_factory, db_session, user, fake_import_queue):
    pending_job = make_job(db_session, user, [("Fight Club", 1999, 5)])
    running_job = make_job(db_session, user, [("The Matrix", 1999, 4)])
    running_job.status = "running"
    finished_job = make_job(db_session, user, [("Toy Story", 1995, 3)])
    finished_job.status = "completed"
    finished_job.processed_rows = 1
    db_session.commit()

    await worker.requeue_unfinished_imports(session_factory, fake_import_queue)

    assert set(fake_import_queue.queued_job_ids) == {pending_job.id, running_job.id}


async def test_no_advisory_locks_are_left_behind(worker_ctx, db_session, user, database_engine):
    job = make_job(db_session, user, [("Fight Club", 1999, 5)])

    await worker.process_import(worker_ctx, str(job.id))

    with database_engine.connect() as connection:
        lock_count = connection.execute(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")).scalar()
    assert lock_count == 0
