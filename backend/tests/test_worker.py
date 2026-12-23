"""Tests for the background worker (backend/worker.py).

These call the job function directly, the same way arq would, with a ctx
dictionary that points at the test database. No Redis or arq process runs.
"""

from uuid import uuid4

import pytest

import worker
from app.models import ImportJob, User
from app.services.import_queue import PROCESS_IMPORT_TASK


@pytest.fixture
def worker_ctx(session_factory):
    # Only what process_import uses so far.
    return {"session_factory": session_factory}


@pytest.fixture
def import_job(db_session):
    user = User(username="bob", email="bob@example.com", password="not-a-real-hash")
    db_session.add(user)
    db_session.commit()

    job = ImportJob(user_id=user.id, source_format="generic", file_sha256="a" * 64, total_rows=2)
    db_session.add(job)
    db_session.commit()
    return job


def test_worker_registers_the_name_the_api_queues():
    registered_names = []
    for function in worker.WorkerSettings.functions:
        registered_names.append(function.name)

    assert PROCESS_IMPORT_TASK in registered_names


async def test_pending_job_is_marked_running(worker_ctx, import_job, db_session):
    result = await worker.process_import(worker_ctx, str(import_job.id))

    assert result == "running"
    db_session.refresh(import_job)
    assert import_job.status == "running"


async def test_running_job_is_taken_over_after_a_crash(worker_ctx, import_job, db_session):
    # A previous worker died after marking the job running.
    import_job.status = "running"
    db_session.commit()

    result = await worker.process_import(worker_ctx, str(import_job.id))

    assert result == "running"


async def test_finished_job_is_left_alone(worker_ctx, import_job, db_session):
    import_job.status = "completed"
    import_job.processed_rows = 2
    db_session.commit()

    result = await worker.process_import(worker_ctx, str(import_job.id))

    assert result == "already finished"
    db_session.refresh(import_job)
    assert import_job.status == "completed"


async def test_missing_job_is_skipped(worker_ctx):
    result = await worker.process_import(worker_ctx, str(uuid4()))

    assert result == "missing"
