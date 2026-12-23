"""import_jobs.error_message: why a whole import failed

Revision ID: 0003_import_job_error
Revises: 0002_import_tables
Create Date: 2026-12-23

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "0003_import_job_error"
down_revision = "0002_import_tables"
branch_labels = None
depends_on = None


def upgrade():
    # Shown to the user when the worker gives up on a job, for example
    # after TMDB was unreachable for too long.
    op.add_column("import_jobs", sa.Column("error_message", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("import_jobs", "error_message")
