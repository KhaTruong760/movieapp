"""import tables: import_jobs and import_rows for watch-history imports

Revision ID: 0002_import_tables
Revises: 0001_baseline
Create Date: 2026-12-23

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0002_import_tables"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade():
    # One row per uploaded file. gen_random_uuid() is built into Postgres 13+.
    op.create_table(
        "import_jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("source_format", sa.String(length=20), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=True),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        # The same user uploading the same file twice must find the old job.
        sa.UniqueConstraint("user_id", "file_sha256", name="uq_import_jobs_user_file"),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="ck_import_jobs_status",
        ),
        sa.CheckConstraint(
            "processed_rows >= 0 AND processed_rows <= total_rows",
            name="ck_import_jobs_progress",
        ),
    )

    # One row per line of the uploaded file. The composite primary key
    # (job_id, row_no) means each line is stored once per job.
    op.create_table(
        "import_rows",
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("import_jobs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("row_no", sa.Integer(), primary_key=True),
        sa.Column("raw_title", sa.Text(), nullable=False),
        sa.Column("raw_year", sa.Integer(), nullable=True),
        sa.Column("raw_rating", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("tmdb_id", sa.Integer(), nullable=True),
        sa.Column("candidates", postgresql.JSONB(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'matched', 'ambiguous', 'failed', 'skipped')",
            name="ck_import_rows_status",
        ),
        sa.CheckConstraint(
            "raw_rating IS NULL OR (raw_rating BETWEEN 1 AND 5)",
            name="ck_import_rows_rating",
        ),
        sa.CheckConstraint(
            "status <> 'matched' OR tmdb_id IS NOT NULL",
            name="ck_import_rows_matched_has_movie",
        ),
    )


def downgrade():
    # import_rows points at import_jobs, so it goes first.
    op.drop_table("import_rows")
    op.drop_table("import_jobs")
