"""Tests for uploading a watch-history CSV (POST /api/v1/imports).

The worker that processes the rows does not exist yet. These tests check
that the upload is saved, queued and protected against duplicates.
fake_import_queue (see conftest.py) stands in for Redis and arq.
"""

from uuid import UUID

from app.models import ImportJob, ImportRow
from app.routers.imports import MAX_UPLOAD_BYTES

LETTERBOXD_RATINGS = (
    "Date,Name,Year,Letterboxd URI,Rating\n"
    "2024-01-05,Fight Club,1999,https://boxd.it/2a9q,4.5\n"
    "2024-02-10,The Matrix,1999,https://boxd.it/2bZ8,3\n"
    "2024-03-15,Bad Row,not-a-year,https://boxd.it/xxxx,3\n"
)


async def upload(client, text, filename="ratings.csv"):
    files = {"file": (filename, text.encode("utf-8"), "text/csv")}
    return await client.post("/api/v1/imports", files=files)


async def test_upload_requires_login(client):
    response = await upload(client, LETTERBOXD_RATINGS)

    assert response.status_code == 401


async def test_upload_returns_202_with_job_id(logged_in_client):
    response = await upload(logged_in_client, LETTERBOXD_RATINGS)

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert body["source_format"] == "letterboxd"
    assert body["total_rows"] == 3
    assert body["processed_rows"] == 0
    assert body["duplicate"] is False
    # Must be a real UUID.
    UUID(body["job_id"])


async def test_upload_saves_job_and_rows(logged_in_client, db_session):
    response = await upload(logged_in_client, LETTERBOXD_RATINGS)
    job_id = UUID(response.json()["job_id"])

    job = db_session.get(ImportJob, job_id)
    assert job.original_filename == "ratings.csv"
    assert len(job.file_sha256) == 64

    rows = db_session.query(ImportRow).filter_by(job_id=job_id).order_by(ImportRow.row_no).all()
    assert len(rows) == 3
    assert rows[0].raw_title == "Fight Club"
    assert rows[0].raw_year == 1999
    assert rows[0].raw_rating == 5
    assert rows[0].status == "pending"
    # The bad row is stored too, already failed, so the user can see it.
    assert rows[2].status == "failed"


async def test_upload_queues_the_job(logged_in_client, fake_import_queue):
    response = await upload(logged_in_client, LETTERBOXD_RATINGS)
    job_id = UUID(response.json()["job_id"])

    assert fake_import_queue.queued_job_ids == [job_id]


async def test_same_file_twice_returns_the_same_job(logged_in_client, db_session):
    first_response = await upload(logged_in_client, LETTERBOXD_RATINGS)
    # Even under a different name, the content is what counts.
    second_response = await upload(logged_in_client, LETTERBOXD_RATINGS, filename="copy.csv")

    assert second_response.status_code == 200
    assert second_response.json()["duplicate"] is True
    assert second_response.json()["job_id"] == first_response.json()["job_id"]
    assert db_session.query(ImportJob).count() == 1
    assert db_session.query(ImportRow).count() == 3


async def test_different_file_creates_a_new_job(logged_in_client, db_session):
    await upload(logged_in_client, LETTERBOXD_RATINGS)
    await upload(logged_in_client, "title\nAlien\n")

    assert db_session.query(ImportJob).count() == 2


async def test_finished_job_is_not_queued_again(logged_in_client, db_session, fake_import_queue):
    response = await upload(logged_in_client, LETTERBOXD_RATINGS)
    job = db_session.get(ImportJob, UUID(response.json()["job_id"]))
    job.status = "completed"
    job.processed_rows = job.total_rows
    db_session.commit()

    await upload(logged_in_client, LETTERBOXD_RATINGS)

    assert len(fake_import_queue.queued_job_ids) == 1


async def test_queue_down_returns_503_but_keeps_the_rows(logged_in_client, db_session, fake_import_queue):
    fake_import_queue.is_down = True

    response = await upload(logged_in_client, LETTERBOXD_RATINGS)

    assert response.status_code == 503
    assert "error" in response.json()
    assert db_session.query(ImportJob).count() == 1


async def test_upload_again_after_queue_failure_queues_the_saved_job(logged_in_client, fake_import_queue):
    fake_import_queue.is_down = True
    await upload(logged_in_client, LETTERBOXD_RATINGS)

    fake_import_queue.is_down = False
    response = await upload(logged_in_client, LETTERBOXD_RATINGS)

    assert response.status_code == 200
    job_id = UUID(response.json()["job_id"])
    assert fake_import_queue.queued_job_ids == [job_id]


async def test_unrecognised_file_returns_400(logged_in_client, db_session, fake_import_queue):
    response = await upload(logged_in_client, "name,score\nAlien,4\n")

    assert response.status_code == 400
    assert "recognise" in response.json()["error"]
    assert db_session.query(ImportJob).count() == 0
    assert fake_import_queue.queued_job_ids == []


async def test_empty_file_returns_400(logged_in_client):
    response = await upload(logged_in_client, "")

    assert response.status_code == 400


async def test_too_large_file_returns_413(logged_in_client):
    huge_text = "title\n" + "x" * MAX_UPLOAD_BYTES

    response = await upload(logged_in_client, huge_text)

    assert response.status_code == 413


async def test_missing_file_returns_400(logged_in_client):
    response = await logged_in_client.post("/api/v1/imports")

    assert response.status_code == 400
