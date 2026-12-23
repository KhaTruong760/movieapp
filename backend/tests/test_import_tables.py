"""Tests for the week 4 import tables (import_jobs and import_rows).

There is no import endpoint yet. These tests check the rules the database
itself enforces, because the endpoint and the worker will rely on them.
"""

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import ImportJob, ImportRow, User

FILE_HASH = "a" * 64
OTHER_FILE_HASH = "b" * 64


@pytest.fixture
def user(db_session):
    new_user = User(username="bob", email="bob@example.com", password="not-a-real-hash")
    db_session.add(new_user)
    db_session.commit()
    return new_user


def make_job(user, file_hash):
    return ImportJob(user_id=user.id, source_format="letterboxd", file_sha256=file_hash, total_rows=2)


def test_new_job_gets_an_id_and_starts_pending(db_session, user):
    job = make_job(user, FILE_HASH)
    db_session.add(job)
    db_session.commit()

    assert job.id is not None
    assert job.status == "pending"
    assert job.processed_rows == 0


def test_same_user_cannot_have_two_jobs_for_the_same_file(db_session, user):
    db_session.add(make_job(user, FILE_HASH))
    db_session.commit()

    db_session.add(make_job(user, FILE_HASH))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_same_user_can_import_a_different_file(db_session, user):
    db_session.add(make_job(user, FILE_HASH))
    db_session.add(make_job(user, OTHER_FILE_HASH))
    db_session.commit()

    assert db_session.query(ImportJob).count() == 2


def test_processed_rows_cannot_go_past_total_rows(db_session, user):
    job = make_job(user, FILE_HASH)
    job.processed_rows = 3
    db_session.add(job)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_rows_store_candidates_as_json(db_session, user):
    job = make_job(user, FILE_HASH)
    candidates = [
        {"tmdb_id": 11, "title": "Solaris", "year": 1972},
        {"tmdb_id": 2103, "title": "Solaris", "year": 2002},
    ]
    job.rows.append(ImportRow(row_no=1, raw_title="Solaris", status="ambiguous", candidates=candidates))
    db_session.add(job)
    db_session.commit()

    db_session.expire_all()
    saved_row = db_session.get(ImportRow, (job.id, 1))
    assert saved_row.candidates == candidates


def test_matched_row_must_have_a_tmdb_id(db_session, user):
    job = make_job(user, FILE_HASH)
    job.rows.append(ImportRow(row_no=1, raw_title="Fight Club", status="matched"))
    db_session.add(job)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_rating_must_be_between_1_and_5(db_session, user):
    job = make_job(user, FILE_HASH)
    job.rows.append(ImportRow(row_no=1, raw_title="Fight Club", raw_rating=6))
    db_session.add(job)

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_deleting_a_job_deletes_its_rows(db_session, user):
    job = make_job(user, FILE_HASH)
    job.rows.append(ImportRow(row_no=1, raw_title="Fight Club"))
    job.rows.append(ImportRow(row_no=2, raw_title="The Matrix"))
    db_session.add(job)
    db_session.commit()

    db_session.delete(job)
    db_session.commit()

    assert db_session.query(ImportRow).count() == 0
