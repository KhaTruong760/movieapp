"""Upload a watch-history CSV to be imported in the background.

POST /imports saves the file's rows and queues a job, then answers 202
Accepted at once. The worker does the slow part (matching each row to a
movie). The other import endpoints (progress, ambiguous rows) come later.
"""

import hashlib

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies import get_current_user, get_import_queue
from app.models import ImportJob, ImportRow, User
from app.services.csv_import import CsvImportError, parse_import_file
from app.services.import_queue import ImportQueue

router = APIRouter()

# 5 MB. A 10,000-row Letterboxd export is well under 1 MB.
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

# Jobs in these states have not finished, so they may need queueing again.
UNFINISHED_STATUSES = ("pending", "running")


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
