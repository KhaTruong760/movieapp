"""baseline schema: create every table from scratch

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-01

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(length=100), nullable=False, unique=True),
        sa.Column("email", sa.String(length=255), nullable=False, unique=True),
        sa.Column("password", sa.String(length=200), nullable=False),
    )

    # movies.id is TMDB's movie id, so it is not auto-generated.
    op.create_table(
        "movies",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("overview", sa.Text(), nullable=True),
        sa.Column("poster_path", sa.String(length=255), nullable=True),
        sa.Column("release_date", sa.Date(), nullable=True),
    )

    # Each of these tables links a user to a movie. The composite primary key
    # (user_id, movie_id) means a user can have a given movie only once.
    op.create_table(
        "watchlist",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("movie_id", sa.Integer(), sa.ForeignKey("movies.id"), primary_key=True),
        sa.Column("added_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )

    op.create_table(
        "viewed",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("movie_id", sa.Integer(), sa.ForeignKey("movies.id"), primary_key=True),
        sa.Column("time_added", sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )

    op.create_table(
        "movie_ratings",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("movie_id", sa.Integer(), sa.ForeignKey("movies.id"), primary_key=True),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("rated_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )

    op.create_table(
        "favorites",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("movie_id", sa.Integer(), sa.ForeignKey("movies.id"), primary_key=True),
        sa.Column("added_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
    )


def downgrade():
    # Drop the link tables first because they reference users and movies.
    op.drop_table("favorites")
    op.drop_table("movie_ratings")
    op.drop_table("viewed")
    op.drop_table("watchlist")
    op.drop_table("movies")
    op.drop_table("users")
