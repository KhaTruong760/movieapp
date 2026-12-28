"""Tests for following an import after the upload (week 4, step 6).

    GET  /api/v1/imports                                  the user's imports
    GET  /api/v1/imports/{job_id}                         progress and counts
    GET  /api/v1/imports/{job_id}/rows?status=...         the rows
    POST /api/v1/imports/{job_id}/rows/{row_no}/resolve   pick the movie

The jobs are written straight into the database, in the state the worker
would leave them, so these tests do not depend on the worker.
"""

from datetime import datetime
from uuid import uuid4

from app.models import ImportJob, ImportRow, Movie, MovieRating, User, Viewed

# The user that logged_in_client is logged in as (see conftest.py).
LOGGED_IN_USERNAME = "alice"

FIGHT_CLUB_ID = 550
MATRIX_ID = 603
UNKNOWN_MOVIE_ID = 999999

CANDIDATES = [
    {"tmdb_id": FIGHT_CLUB_ID, "title": "Fight Club", "year": 1999, "poster_path": "/fight-club.jpg"},
    {"tmdb_id": MATRIX_ID, "title": "The Matrix", "year": 1999, "poster_path": "/matrix.jpg"},
]


def get_user(db_session):
    return db_session.query(User).filter_by(username=LOGGED_IN_USERNAME).one()


def make_other_user(db_session):
    other_user = User(username="bob", email="bob@example.com", password="not-a-real-hash")
    db_session.add(other_user)
    db_session.commit()
    return other_user


def make_job(db_session, user, status="running"):
    """A job with one row of every status, as the worker would leave it.

    Rows 1-4 have been processed (processed_rows = 4). Row 5 has not.
    """
    job = ImportJob(
        user_id=user.id,
        status=status,
        source_format="letterboxd",
        original_filename="ratings.csv",
        file_sha256=uuid4().hex + uuid4().hex,
        total_rows=5,
        processed_rows=4,
    )
    job.rows.append(
        ImportRow(row_no=1, raw_title="Toy Story", raw_year=1995, raw_rating=5, status="matched", tmdb_id=862)
    )
    job.rows.append(
        ImportRow(row_no=2, raw_title="Fight", raw_year=1999, raw_rating=4, status="ambiguous", candidates=CANDIDATES)
    )
    job.rows.append(
        ImportRow(
            row_no=3,
            raw_title="Nonexistent Film",
            raw_year=2001,
            raw_rating=None,
            status="failed",
            error_message="No movie found with this title.",
        )
    )
    job.rows.append(ImportRow(row_no=4, raw_title="Some Show", raw_year=2010, status="skipped"))
    job.rows.append(ImportRow(row_no=5, raw_title="Alien", raw_year=1979, status="pending"))
    db_session.add(job)
    db_session.commit()
    return job


def get_row(db_session, job, row_no):
    # expire_all: the API changed the row in another session, so forget
    # what this session remembers and read it again.
    db_session.expire_all()
    return db_session.get(ImportRow, (job.id, row_no))


def resolve_url(job, row_no):
    return f"/api/v1/imports/{job.id}/rows/{row_no}/resolve"


def make_job_created_at(db_session, user, created_at, filename):
    job = make_job(db_session, user)
    job.created_at = created_at
    job.original_filename = filename
    db_session.commit()
    return job


# ---------------------------------------------------------------------------
# GET /imports
# ---------------------------------------------------------------------------


async def test_list_requires_login(client):
    response = await client.get("/api/v1/imports")

    assert response.status_code == 401


async def test_list_is_empty_for_a_new_user(logged_in_client):
    response = await logged_in_client.get("/api/v1/imports")

    assert response.status_code == 200
    assert response.json() == {"total": 0, "limit": 20, "offset": 0, "imports": []}


async def test_list_shows_newest_import_first(logged_in_client, db_session):
    user = get_user(db_session)
    make_job_created_at(db_session, user, datetime(2026, 1, 1), "old.csv")
    make_job_created_at(db_session, user, datetime(2026, 3, 1), "newest.csv")
    make_job_created_at(db_session, user, datetime(2026, 2, 1), "middle.csv")

    response = await logged_in_client.get("/api/v1/imports")

    body = response.json()
    assert body["total"] == 3
    filenames = []
    for job in body["imports"]:
        filenames.append(job["original_filename"])
    assert filenames == ["newest.csv", "middle.csv", "old.csv"]


async def test_list_entries_look_like_the_single_job_answer(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    list_response = await logged_in_client.get("/api/v1/imports")
    single_response = await logged_in_client.get(f"/api/v1/imports/{job.id}")

    assert list_response.json()["imports"][0] == single_response.json()


async def test_list_counts_rows_separately_for_each_job(logged_in_client, db_session):
    user = get_user(db_session)
    older_job = make_job_created_at(db_session, user, datetime(2026, 1, 1), "old.csv")
    newer_job = make_job_created_at(db_session, user, datetime(2026, 2, 1), "new.csv")
    # Change one row of the newer job only.
    row = db_session.get(ImportRow, (newer_job.id, 5))
    row.status = "failed"
    db_session.commit()

    response = await logged_in_client.get("/api/v1/imports")

    newer_counts = response.json()["imports"][0]["row_counts"]
    older_counts = response.json()["imports"][1]["row_counts"]
    assert newer_counts == {"pending": 0, "matched": 1, "ambiguous": 1, "failed": 2, "skipped": 1}
    assert older_counts == {"pending": 1, "matched": 1, "ambiguous": 1, "failed": 1, "skipped": 1}
    assert response.json()["imports"][1]["job_id"] == str(older_job.id)


async def test_list_comes_in_pages(logged_in_client, db_session):
    user = get_user(db_session)
    make_job_created_at(db_session, user, datetime(2026, 1, 1), "first.csv")
    make_job_created_at(db_session, user, datetime(2026, 2, 1), "second.csv")
    make_job_created_at(db_session, user, datetime(2026, 3, 1), "third.csv")

    response = await logged_in_client.get("/api/v1/imports?limit=1&offset=1")

    body = response.json()
    assert body["total"] == 3
    assert body["limit"] == 1
    assert body["offset"] == 1
    assert len(body["imports"]) == 1
    assert body["imports"][0]["original_filename"] == "second.csv"


async def test_list_shows_only_the_users_own_imports(logged_in_client, db_session):
    make_job(db_session, make_other_user(db_session))
    own_job = make_job(db_session, get_user(db_session))

    response = await logged_in_client.get("/api/v1/imports")

    body = response.json()
    assert body["total"] == 1
    assert body["imports"][0]["job_id"] == str(own_job.id)


async def test_list_page_size_over_the_limit_is_400(logged_in_client):
    response = await logged_in_client.get("/api/v1/imports?limit=1000")

    assert response.status_code == 400


# ---------------------------------------------------------------------------
# GET /imports/{job_id}
# ---------------------------------------------------------------------------


async def test_progress_requires_login(client):
    response = await client.get(f"/api/v1/imports/{uuid4()}")

    assert response.status_code == 401


async def test_progress_shows_job_and_counts_per_status(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    response = await logged_in_client.get(f"/api/v1/imports/{job.id}")

    assert response.status_code == 200
    body = response.json()
    assert body["job_id"] == str(job.id)
    assert body["status"] == "running"
    assert body["source_format"] == "letterboxd"
    assert body["original_filename"] == "ratings.csv"
    assert body["total_rows"] == 5
    assert body["processed_rows"] == 4
    assert body["error_message"] is None
    assert body["created_at"] is not None
    assert body["finished_at"] is None
    assert body["row_counts"] == {"pending": 1, "matched": 1, "ambiguous": 1, "failed": 1, "skipped": 1}
    assert "duplicate" not in body


async def test_progress_shows_why_a_job_failed(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session), status="failed")
    job.error_message = "The movie service was unavailable for too long."
    db_session.commit()

    response = await logged_in_client.get(f"/api/v1/imports/{job.id}")

    assert response.json()["error_message"] == "The movie service was unavailable for too long."


async def test_progress_of_unknown_job_is_404(logged_in_client):
    response = await logged_in_client.get(f"/api/v1/imports/{uuid4()}")

    assert response.status_code == 404


async def test_progress_of_another_users_job_is_404(logged_in_client, db_session):
    job = make_job(db_session, make_other_user(db_session))

    response = await logged_in_client.get(f"/api/v1/imports/{job.id}")

    assert response.status_code == 404


async def test_job_id_that_is_not_a_uuid_is_400(logged_in_client):
    response = await logged_in_client.get("/api/v1/imports/not-a-uuid")

    assert response.status_code == 400


# ---------------------------------------------------------------------------
# GET /imports/{job_id}/rows
# ---------------------------------------------------------------------------


async def test_rows_are_listed_in_file_order(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    response = await logged_in_client.get(f"/api/v1/imports/{job.id}/rows")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 5
    row_numbers = []
    for row in body["rows"]:
        row_numbers.append(row["row_no"])
    assert row_numbers == [1, 2, 3, 4, 5]


async def test_rows_can_be_filtered_by_status(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    response = await logged_in_client.get(f"/api/v1/imports/{job.id}/rows?status=ambiguous")

    body = response.json()
    assert body["total"] == 1
    ambiguous_row = body["rows"][0]
    assert ambiguous_row["row_no"] == 2
    assert ambiguous_row["raw_title"] == "Fight"
    assert ambiguous_row["candidates"] == CANDIDATES


async def test_rows_come_in_pages(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    response = await logged_in_client.get(f"/api/v1/imports/{job.id}/rows?limit=2&offset=2")

    body = response.json()
    # total counts every row, not only the ones on this page.
    assert body["total"] == 5
    assert body["limit"] == 2
    assert body["offset"] == 2
    assert body["rows"][0]["row_no"] == 3
    assert body["rows"][1]["row_no"] == 4


async def test_unknown_status_filter_is_400(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    response = await logged_in_client.get(f"/api/v1/imports/{job.id}/rows?status=banana")

    assert response.status_code == 400


async def test_page_size_over_the_limit_is_400(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    response = await logged_in_client.get(f"/api/v1/imports/{job.id}/rows?limit=10000")

    assert response.status_code == 400


async def test_rows_of_another_users_job_are_404(logged_in_client, db_session):
    job = make_job(db_session, make_other_user(db_session))

    response = await logged_in_client.get(f"/api/v1/imports/{job.id}/rows")

    assert response.status_code == 404


# ---------------------------------------------------------------------------
# POST /imports/{job_id}/rows/{row_no}/resolve
# ---------------------------------------------------------------------------


async def test_resolving_an_ambiguous_row_adds_the_movie_to_the_library(logged_in_client, db_session):
    user = get_user(db_session)
    job = make_job(db_session, user)

    response = await logged_in_client.post(resolve_url(job, 2), json={"tmdb_id": FIGHT_CLUB_ID})

    assert response.status_code == 200
    assert response.json()["status"] == "matched"
    assert response.json()["tmdb_id"] == FIGHT_CLUB_ID

    row = get_row(db_session, job, 2)
    assert row.status == "matched"
    assert row.tmdb_id == FIGHT_CLUB_ID

    # The full movie was copied from TMDB, not only what the candidate had.
    movie = db_session.get(Movie, FIGHT_CLUB_ID)
    assert movie.overview == "An insomniac office worker..."
    assert movie.release_date is not None

    assert db_session.query(Viewed).filter_by(user_id=user.id, movie_id=FIGHT_CLUB_ID).count() == 1
    rating = db_session.query(MovieRating).filter_by(user_id=user.id, movie_id=FIGHT_CLUB_ID).one()
    assert rating.rating == 4


async def test_resolved_movie_shows_up_in_viewed_list(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    await logged_in_client.post(resolve_url(job, 2), json={"tmdb_id": MATRIX_ID})
    response = await logged_in_client.get("/api/v1/viewed")

    viewed_ids = []
    for movie in response.json():
        viewed_ids.append(movie["movie_id"])
    assert MATRIX_ID in viewed_ids


async def test_resolving_a_failed_row_without_rating_adds_no_rating(logged_in_client, db_session):
    user = get_user(db_session)
    job = make_job(db_session, user)

    response = await logged_in_client.post(resolve_url(job, 3), json={"tmdb_id": MATRIX_ID})

    assert response.status_code == 200
    row = get_row(db_session, job, 3)
    assert row.status == "matched"
    assert row.error_message is None
    assert db_session.query(Viewed).filter_by(user_id=user.id, movie_id=MATRIX_ID).count() == 1
    assert db_session.query(MovieRating).filter_by(user_id=user.id).count() == 0


async def test_resolving_keeps_an_existing_viewed_date_and_replaces_the_rating(logged_in_client, db_session):
    user = get_user(db_session)
    job = make_job(db_session, user)
    await logged_in_client.post("/api/v1/viewed/add", json={"id": FIGHT_CLUB_ID})
    await logged_in_client.post("/api/v1/rating/update", json={"movieID": FIGHT_CLUB_ID, "rating": 1})
    original_viewed = db_session.query(Viewed).filter_by(user_id=user.id, movie_id=FIGHT_CLUB_ID).one()
    original_time = original_viewed.time_added

    response = await logged_in_client.post(resolve_url(job, 2), json={"tmdb_id": FIGHT_CLUB_ID})

    assert response.status_code == 200
    db_session.expire_all()
    viewed = db_session.query(Viewed).filter_by(user_id=user.id, movie_id=FIGHT_CLUB_ID).one()
    assert viewed.time_added == original_time
    rating = db_session.query(MovieRating).filter_by(user_id=user.id, movie_id=FIGHT_CLUB_ID).one()
    assert rating.rating == 4


async def test_resolving_the_same_row_twice_is_409(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))
    await logged_in_client.post(resolve_url(job, 2), json={"tmdb_id": FIGHT_CLUB_ID})

    response = await logged_in_client.post(resolve_url(job, 2), json={"tmdb_id": MATRIX_ID})

    assert response.status_code == 409
    assert get_row(db_session, job, 2).tmdb_id == FIGHT_CLUB_ID


async def test_matched_skipped_and_pending_rows_cannot_be_resolved(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    for row_no in [1, 4, 5]:
        response = await logged_in_client.post(resolve_url(job, row_no), json={"tmdb_id": FIGHT_CLUB_ID})
        assert response.status_code == 409, row_no


async def test_resolving_with_a_movie_tmdb_does_not_know_is_404(logged_in_client, db_session):
    user = get_user(db_session)
    job = make_job(db_session, user)

    response = await logged_in_client.post(resolve_url(job, 2), json={"tmdb_id": UNKNOWN_MOVIE_ID})

    assert response.status_code == 404
    assert get_row(db_session, job, 2).status == "ambiguous"
    assert db_session.query(Viewed).filter_by(user_id=user.id).count() == 0


async def test_resolving_while_tmdb_is_down_is_502_and_changes_nothing(
    logged_in_client, db_session, fake_tmdb_client
):
    job = make_job(db_session, get_user(db_session))
    fake_tmdb_client.is_down = True

    response = await logged_in_client.post(resolve_url(job, 2), json={"tmdb_id": FIGHT_CLUB_ID})

    assert response.status_code == 502
    assert get_row(db_session, job, 2).status == "ambiguous"


async def test_resolving_an_unknown_row_is_404(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    response = await logged_in_client.post(resolve_url(job, 99), json={"tmdb_id": FIGHT_CLUB_ID})

    assert response.status_code == 404


async def test_resolving_a_row_of_another_users_job_is_404(logged_in_client, db_session):
    other_user = make_other_user(db_session)
    job = make_job(db_session, other_user)

    response = await logged_in_client.post(resolve_url(job, 2), json={"tmdb_id": FIGHT_CLUB_ID})

    assert response.status_code == 404
    assert get_row(db_session, job, 2).status == "ambiguous"
    assert db_session.query(Viewed).count() == 0


async def test_resolve_without_tmdb_id_is_400(logged_in_client, db_session):
    job = make_job(db_session, get_user(db_session))

    response = await logged_in_client.post(resolve_url(job, 2), json={})

    assert response.status_code == 400
