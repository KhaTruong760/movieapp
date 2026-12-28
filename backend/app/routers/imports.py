"""Upload a watch-history CSV to be imported in the background.

POST /imports saves the file's rows and queues a job, then answers 202
Accepted at once. The worker does the slow part (matching each row to a
movie). The other endpoints let the frontend follow the job:

    GET  /imports                                       the user's imports, newest first
    GET  /imports/{job_id}                              progress and counts
    GET  /imports/{job_id}/rows?status=ambiguous        the rows themselves
    POST /imports/{job_id}/rows/{row_no}/resolve        the user picks the movie
"""

import hashlib
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies import get_current_user, get_import_queue, get_tmdb_client
from app.models import ImportJob, ImportRow, MovieRating, User, Viewed
from app.schemas import ResolveImportRowRequest
from app.services.csv_import import CsvImportError, parse_import_file
from app.services.import_queue import ImportQueue
from app.services.tmdb import TmdbClient, get_or_create_movie

router = APIRouter()

# 5 MB. A 10,000-row Letterboxd export is well under 1 MB.
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

# Jobs in these states have not finished, so they may need queueing again.
UNFINISHED_STATUSES = ("pending", "running")

# Every status a row can have, the same list as the CHECK constraint on
# import_rows.status.
ROW_STATUSES = ("pending", "matched", "ambiguous", "failed", "skipped")

# Rows the user may resolve by picking a movie. "ambiguous" rows have
# candidates to choose from. "failed" rows found no match, but the user
# may still know which movie they meant.
RESOLVABLE_ROW_STATUSES = ("ambiguous", "failed")

# How many rows GET /imports/{job_id}/rows returns at most in one page.
DEFAULT_ROWS_PAGE_SIZE = 100
MAX_ROWS_PAGE_SIZE = 500

# How many jobs GET /imports returns at most in one page.
DEFAULT_JOBS_PAGE_SIZE = 20
MAX_JOBS_PAGE_SIZE = 100


@router.post("/imports")
async def create_import(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
    import_queue: ImportQueue = Depends(get_import_queue),
):
    file_bytes = await read_upload(file)
    file_sha256 = hashlib.sha256(file_bytes).hexdigest()

    # The same file uploaded again (a double click, a retry after a timeout)
    # must not import everything twice. Hand back the job we already have.
    existing_job = find_job_for_file(db, current.id, file_sha256)
    if existing_job:
        return await respond_with_existing_job(existing_job, import_queue)

    try:
        parsed_file = parse_import_file(file_bytes)
    except CsvImportError as error:
        raise HTTPException(status_code=400, detail=str(error))

    job = ImportJob(
        user_id=current.id,
        status="pending",
        source_format=parsed_file.source_format,
        original_filename=file.filename,
        file_sha256=file_sha256,
        total_rows=len(parsed_file.rows),
        processed_rows=0,
    )
    for parsed_row in parsed_file.rows:
        import_row = ImportRow(
            row_no=parsed_row.row_no,
            raw_title=parsed_row.title,
            raw_year=parsed_row.year,
            raw_rating=parsed_row.rating,
            status=parsed_row.status,
            error_message=parsed_row.error_message,
        )
        job.rows.append(import_row)

    # The job and all its rows are saved in one transaction: either the
    # whole file is stored, or none of it is.
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        # Two identical uploads arrived at the same moment. Both passed the
        # check above, but the UNIQUE(user_id, file_sha256) constraint only
        # let one of them save. This is the other one, so return the winner.
        db.rollback()
        existing_job = find_job_for_file(db, current.id, file_sha256)
        return await respond_with_existing_job(existing_job, import_queue)

    await queue_job(import_queue, job)
    return JSONResponse(job_summary(job, duplicate=False), status_code=202)


async def read_upload(file: UploadFile) -> bytes:
    # Read one byte more than allowed, so we can tell "exactly at the
    # limit" apart from "over the limit" without reading a huge file.
    file_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The file is too large. The limit is 5 MB.")
    if len(file_bytes) == 0:
        raise HTTPException(status_code=400, detail="The file is empty.")
    return file_bytes


def find_job_for_file(db: Session, user_id: int, file_sha256: str) -> ImportJob | None:
    return db.query(ImportJob).filter_by(user_id=user_id, file_sha256=file_sha256).first()


async def respond_with_existing_job(job: ImportJob, import_queue: ImportQueue) -> JSONResponse:
    # If an earlier upload saved the job but could not queue it (Redis was
    # down), uploading again is how the user retries, so queue it now.
    # Queueing a job that is already queued or running does nothing.
    if job.status in UNFINISHED_STATUSES:
        await queue_job(import_queue, job)

    # 200, not 202: nothing new was accepted, this job already existed.
    return JSONResponse(job_summary(job, duplicate=True), status_code=200)


async def queue_job(import_queue: ImportQueue, job: ImportJob) -> None:
    try:
        await import_queue.enqueue_import(job.id)
    except RedisError as error:
        # The rows are saved, so nothing is lost. Uploading the same file
        # again finds this job and tries to queue it again.
        print(f"Could not queue import job {job.id}: {error}")
        raise HTTPException(
            status_code=503,
            detail="Your file was saved but the import could not be started. Please upload it again in a moment.",
        )


def job_summary(job: ImportJob, duplicate: bool) -> dict:
    return {
        "job_id": str(job.id),
        "status": job.status,
        "source_format": job.source_format,
        "total_rows": job.total_rows,
        "processed_rows": job.processed_rows,
        "duplicate": duplicate,
    }


@router.get("/imports")
def list_imports(
    limit: int = Query(default=DEFAULT_JOBS_PAGE_SIZE, ge=1, le=MAX_JOBS_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """The current user's imports, newest first.

    Each job looks exactly like the answer of GET /imports/{job_id}, so the
    frontend can show one with the same code. "?limit=1" gives the latest
    import, for example to show it again after a page reload.
    """
    query = db.query(ImportJob).filter(ImportJob.user_id == current.id)
    total = query.count()

    # The id is a tie-breaker, so two jobs created at the same moment still
    # come in the same order on every request, and paging never skips one.
    jobs = (
        query.order_by(ImportJob.created_at.desc(), ImportJob.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    job_ids = []
    for job in jobs:
        job_ids.append(job.id)
    # One query for the counts of every job on this page, not one per job.
    row_counts_by_job_id = count_rows_by_status_for_jobs(db, job_ids)

    job_dicts = []
    for job in jobs:
        job_dicts.append(job_details(job, row_counts_by_job_id[job.id]))

    return {"total": total, "limit": limit, "offset": offset, "imports": job_dicts}


@router.get("/imports/{job_id}")
def get_import(
    job_id: UUID,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """Progress of one import. The frontend polls this every 2 seconds."""
    job = find_job_of_user(db, job_id, current.id)
    row_counts = count_rows_by_status(db, job.id)
    return job_details(job, row_counts)


@router.get("/imports/{job_id}/rows")
def list_import_rows(
    job_id: UUID,
    status: Optional[str] = None,
    limit: int = Query(default=DEFAULT_ROWS_PAGE_SIZE, ge=1, le=MAX_ROWS_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """The rows of one import in file order, optionally only one status.

    A file can have 10,000 rows, so they come in pages: "limit" rows,
    starting after the first "offset" rows. "total" is how many rows match
    the filter altogether, so the frontend knows whether there are more.
    """
    job = find_job_of_user(db, job_id, current.id)

    if status is not None and status not in ROW_STATUSES:
        allowed = ", ".join(ROW_STATUSES)
        raise HTTPException(status_code=400, detail=f"Unknown status. Use one of: {allowed}.")

    query = db.query(ImportRow).filter(ImportRow.job_id == job.id)
    if status is not None:
        query = query.filter(ImportRow.status == status)

    total = query.count()
    rows = query.order_by(ImportRow.row_no).offset(offset).limit(limit).all()

    row_dicts = []
    for row in rows:
        row_dicts.append(import_row_to_dict(row))

    return {"total": total, "limit": limit, "offset": offset, "rows": row_dicts}


@router.post("/imports/{job_id}/rows/{row_no}/resolve")
async def resolve_import_row(
    job_id: UUID,
    row_no: int,
    payload: ResolveImportRowRequest,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
    tmdb_client: TmdbClient = Depends(get_tmdb_client),
):
    """The user says which movie an ambiguous (or failed) row means.

    The movie is added to their viewed list, with the row's rating if it
    has one, exactly as if the worker had matched it.
    """
    job = find_job_of_user(db, job_id, current.id)
    row = find_row_of_job(db, job.id, row_no)
    check_row_can_be_resolved(row)

    # The candidates only hold a title, year and poster, so copy the full
    # movie (overview, release date) from TMDB into our movies table first.
    # If TMDB is down, the TmdbError becomes a 502 (see app/main.py) and
    # the row stays as it was, so the user can simply try again.
    movie = await get_or_create_movie(db, tmdb_client, payload.tmdb_id)
    if movie is None:
        raise HTTPException(status_code=404, detail="Movie not found in TMDB")

    # get_or_create_movie may have committed, so load the row again, this
    # time locked: if the same row is resolved twice at the same moment,
    # the second request waits here and then sees it is already matched.
    row = find_row_of_job(db, job.id, row_no, lock_for_update=True)
    check_row_can_be_resolved(row)

    row.status = "matched"
    row.tmdb_id = movie.id
    row.error_message = None
    add_to_viewed(db, current.id, movie.id)
    if row.raw_rating is not None:
        save_rating(db, current.id, movie.id, row.raw_rating)

    # The row and the library change are saved together, or not at all.
    db.commit()
    return import_row_to_dict(row)


def find_job_of_user(db: Session, job_id: UUID, user_id: int) -> ImportJob:
    job = db.get(ImportJob, job_id)
    # Another user's job gets the same 404 as a job that does not exist,
    # so nobody can find out which job ids are in use.
    if job is None or job.user_id != user_id:
        raise HTTPException(status_code=404, detail="Import not found")
    return job


def find_row_of_job(db: Session, job_id: UUID, row_no: int, lock_for_update: bool = False) -> ImportRow:
    query = db.query(ImportRow).filter(ImportRow.job_id == job_id, ImportRow.row_no == row_no)
    if lock_for_update:
        # populate_existing: the session may already hold this row from an
        # earlier read. Overwrite it with what the database says now,
        # otherwise we would check an out-of-date status.
        query = query.with_for_update().populate_existing()
    row = query.first()
    if row is None:
        raise HTTPException(status_code=404, detail="Row not found")
    return row


def check_row_can_be_resolved(row: ImportRow) -> None:
    if row.status in RESOLVABLE_ROW_STATUSES:
        return
    if row.status == "pending":
        message = "This row has not been processed yet."
    elif row.status == "matched":
        message = "This row is already matched to a movie."
    else:
        message = "This row was skipped."
    # 409 Conflict: the request is fine, but the row is not in a state
    # where it can be resolved.
    raise HTTPException(status_code=409, detail=message)


def add_to_viewed(db: Session, user_id: int, movie_id: int) -> None:
    # Already viewed: keep the original date, like the worker does.
    statement = insert(Viewed).values(user_id=user_id, movie_id=movie_id)
    statement = statement.on_conflict_do_nothing()
    db.execute(statement)


def save_rating(db: Session, user_id: int, movie_id: int, rating: int) -> None:
    # Already rated: the imported rating replaces the old one, like the worker does.
    statement = insert(MovieRating).values(user_id=user_id, movie_id=movie_id, rating=rating)
    statement = statement.on_conflict_do_update(
        index_elements=[MovieRating.user_id, MovieRating.movie_id],
        set_={"rating": statement.excluded.rating, "rated_at": func.now()},
    )
    db.execute(statement)


def job_details(job: ImportJob, row_counts: dict) -> dict:
    """Everything about one job, as GET /imports and GET /imports/{job_id} show it."""
    details = job_summary(job, duplicate=False)
    # "duplicate" only means something as the answer to an upload.
    del details["duplicate"]

    details["original_filename"] = job.original_filename
    details["error_message"] = job.error_message
    details["created_at"] = format_datetime(job.created_at)
    details["finished_at"] = format_datetime(job.finished_at)
    details["row_counts"] = row_counts
    return details


def count_rows_by_status(db: Session, job_id: UUID) -> dict:
    row_counts_by_job_id = count_rows_by_status_for_jobs(db, [job_id])
    return row_counts_by_job_id[job_id]


def count_rows_by_status_for_jobs(db: Session, job_ids: list) -> dict:
    """For each job id, how many of its rows have each status.

    Returns {job_id: {"pending": 0, "matched": 12, ...}}. Every job and
    every status is in the answer, with 0 where there are no rows, so the
    frontend always gets all five keys.
    """
    row_counts_by_job_id = {}
    for job_id in job_ids:
        counts = {}
        for status in ROW_STATUSES:
            counts[status] = 0
        row_counts_by_job_id[job_id] = counts

    if len(job_ids) == 0:
        return row_counts_by_job_id

    results = (
        db.query(ImportRow.job_id, ImportRow.status, func.count())
        .filter(ImportRow.job_id.in_(job_ids))
        .group_by(ImportRow.job_id, ImportRow.status)
        .all()
    )
    for job_id, status, number_of_rows in results:
        row_counts_by_job_id[job_id][status] = number_of_rows
    return row_counts_by_job_id


def import_row_to_dict(row: ImportRow) -> dict:
    return {
        "row_no": row.row_no,
        "raw_title": row.raw_title,
        "raw_year": row.raw_year,
        "raw_rating": row.raw_rating,
        "status": row.status,
        "tmdb_id": row.tmdb_id,
        "candidates": row.candidates,
        "error_message": row.error_message,
    }


def format_datetime(value) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()
