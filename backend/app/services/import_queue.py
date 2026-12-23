"""Hands import jobs to the background worker through a Redis queue (arq).

The API never processes an uploaded file itself: it saves the rows, puts
the job id on this queue and answers right away. The worker (a separate
process, see backend/worker.py) takes job ids off the queue and does the
slow part.

Only the job id goes on the queue, never the rows. The rows are already in
Postgres, which is the one place that knows how far a job has got.
"""

from uuid import UUID, uuid4

from arq.connections import ArqRedis

# The name of the worker function that processes one import. The worker
# registers a function with exactly this name.
PROCESS_IMPORT_TASK = "process_import"

# If Redis does not answer within a second, give up so the upload request
# gets a clear error instead of hanging.
REDIS_TIMEOUT_SECONDS = 1.0


class ImportQueue:
    def __init__(self, arq_redis: ArqRedis):
        self.arq_redis = arq_redis

    @classmethod
    def from_url(cls, redis_url: str) -> "ImportQueue":
        """Create a queue for a real Redis. Like MovieCache, this does not
        connect yet, so the API still starts when Redis is down."""
        arq_redis = ArqRedis.from_url(
            redis_url,
            socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
            socket_timeout=REDIS_TIMEOUT_SECONDS,
        )
        return cls(arq_redis)

    async def enqueue_import(self, job_id: UUID) -> None:
        """Ask the worker to process this import job.

        Safe to call more than once for the same job. arq refuses a second
        job with the same _job_id while the first is still queued, running
        or recently finished, so the job is never processed twice at once.

        Raises redis.exceptions.RedisError if Redis cannot be reached.
        """
        await self.arq_redis.enqueue_job(
            PROCESS_IMPORT_TASK,
            str(job_id),
            _job_id=f"import:{job_id}",
        )

    async def enqueue_import_after_restart(self, job_id: UUID) -> None:
        """Queue an unfinished job again when a worker starts.

        This needs a new, unique arq id. If the previous worker was killed,
        arq still has the old "import:<id>" job marked as in progress, so
        enqueue_import would be refused until that marker expires.
        """
        await self.arq_redis.enqueue_job(
            PROCESS_IMPORT_TASK,
            str(job_id),
            _job_id=f"import:{job_id}:restart:{uuid4().hex}",
        )

    async def close(self) -> None:
        await self.arq_redis.aclose()
