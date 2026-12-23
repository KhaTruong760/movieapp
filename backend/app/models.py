from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.db import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(100), nullable=False, unique=True)
    email = Column(String(255), nullable=False, unique=True)
    password = Column(String(200), nullable=False)

    watchlist = relationship("Movie", secondary="watchlist", backref="watchlist_users")
    viewed = relationship("Movie", secondary="viewed", backref="viewed_users")


class Movie(Base):
    __tablename__ = "movies"

    # The id is TMDB's movie id, so the database must not generate it.
    id = Column(Integer, primary_key=True, autoincrement=False)
    title = Column(String(255), nullable=False)
    overview = Column(Text)
    poster_path = Column(String(255))
    release_date = Column(Date)

    ratings = relationship("MovieRating", backref="movie")


class Watchlist(Base):
    __tablename__ = "watchlist"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    movie_id = Column(Integer, ForeignKey("movies.id"), primary_key=True)
    added_at = Column(DateTime, server_default=func.now())


class MovieRating(Base):
    __tablename__ = "movie_ratings"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    movie_id = Column(Integer, ForeignKey("movies.id"), primary_key=True)
    rating = Column(Integer, nullable=False)
    rated_at = Column(DateTime, server_default=func.now())


class Viewed(Base):
    __tablename__ = "viewed"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    movie_id = Column(Integer, ForeignKey("movies.id"), primary_key=True)
    time_added = Column(DateTime, server_default=func.now())


class Favorite(Base):
    __tablename__ = "favorites"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    movie_id = Column(Integer, ForeignKey("movies.id"), primary_key=True)
    added_at = Column(DateTime, server_default=func.now())


class ImportJob(Base):
    """One uploaded watch-history file (Letterboxd, IMDb or a plain CSV).

    The file is processed in the background by the worker. This row is what
    the frontend polls to show progress, so it only holds the job's overall
    state. The individual lines of the file live in import_rows.
    """

    __tablename__ = "import_jobs"

    # A random UUID instead of 1, 2, 3... so one user cannot guess another
    # user's job id from their own.
    id = Column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

    # pending -> running -> completed, or failed if the whole job gave up.
    status = Column(String(20), nullable=False, server_default="pending")

    # Which export the file came from: letterboxd, imdb or generic.
    source_format = Column(String(20), nullable=False)
    original_filename = Column(String(255))

    # SHA-256 of the uploaded bytes. Together with user_id it is unique, so
    # uploading the exact same file twice finds the old job instead of
    # importing everything again.
    file_sha256 = Column(String(64), nullable=False)

    total_rows = Column(Integer, nullable=False, server_default="0")
    # The checkpoint. The worker raises this in the same transaction as each
    # batch it saves, so a restarted worker knows where to carry on.
    processed_rows = Column(Integer, nullable=False, server_default="0")

    created_at = Column(DateTime, server_default=func.now())
    finished_at = Column(DateTime)
    # Why the whole job failed, shown to the user. Empty unless status is failed.
    error_message = Column(Text)

    rows = relationship(
        "ImportRow",
        backref="job",
        cascade="all, delete-orphan",
        order_by="ImportRow.row_no",
    )

    __table_args__ = (
        UniqueConstraint("user_id", "file_sha256", name="uq_import_jobs_user_file"),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="ck_import_jobs_status",
        ),
        CheckConstraint(
            "processed_rows >= 0 AND processed_rows <= total_rows",
            name="ck_import_jobs_progress",
        ),
    )


class ImportRow(Base):
    """One line of an uploaded file and what we decided it means.

    Rows are saved exactly as the user wrote them (raw_*) when the file is
    uploaded. The worker later fills in tmdb_id, or marks the row ambiguous
    and stores the best few guesses in candidates for the user to pick from.
    """

    __tablename__ = "import_rows"

    job_id = Column(UUID(as_uuid=True), ForeignKey("import_jobs.id", ondelete="CASCADE"), primary_key=True)
    # Position in the file, starting at 1. Lets us say "row 42 failed" and
    # lets the worker process rows in order.
    row_no = Column(Integer, primary_key=True)

    raw_title = Column(Text, nullable=False)
    raw_year = Column(Integer)
    # Already converted to our 1-5 scale. Empty for "watched, not rated".
    raw_rating = Column(Integer)

    # pending:   not looked at yet
    # matched:   tmdb_id is set and the movie was added to the user's library
    # ambiguous: several movies fit equally well, see candidates
    # failed:    no match, or an error that kept happening after retries
    # skipped:   the user chose not to import this row
    status = Column(String(20), nullable=False, server_default="pending")

    # Not a foreign key to movies: a TMDB match may not be in our movies
    # table yet. The worker saves the movie when it adds it to the library.
    tmdb_id = Column(Integer)
    # For ambiguous rows, e.g. [{"tmdb_id": 1, "title": "...", "year": 2001}, ...]
    candidates = Column(JSONB)
    error_message = Column(Text)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'matched', 'ambiguous', 'failed', 'skipped')",
            name="ck_import_rows_status",
        ),
        CheckConstraint(
            "raw_rating IS NULL OR (raw_rating BETWEEN 1 AND 5)",
            name="ck_import_rows_rating",
        ),
        CheckConstraint(
            "status <> 'matched' OR tmdb_id IS NOT NULL",
            name="ck_import_rows_matched_has_movie",
        ),
    )
