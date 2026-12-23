"""Shared test setup.

pytest loads this file automatically before any test runs. Every fixture
defined here can be used by any test just by naming it as a parameter.

How the pieces fit together:

    postgres_url        one real Postgres container for the whole test run,
                        with the Alembic migrations applied
    database_engine     a SQLAlchemy engine connected to that container
    clean_database      empties every table after each test (autouse)
    fake_tmdb_client    a pretend TMDB that never touches the internet
    fake_redis_server   a pretend Redis that lives in memory
    movie_cache         the app's cache, stored in that pretend Redis
    fake_import_queue   a pretend job queue that remembers what was queued
    local_catalogue     a three-movie stand-in for the 10k movie CSV
    fake_external_*     replaces Cloudflare with a fake (autouse)
    app                 a fresh FastAPI app that uses the test database,
                        the fake TMDB client and cache, and the small catalogue
    client              an HTTP client that talks to that app in memory
    registered_user     a user that already exists
    logged_in_client    a client whose session cookie belongs to that user
"""

import csv
import os
from pathlib import Path

# The app reads its settings the moment app.config is imported, and refuses
# to start if a required variable is missing. So these must be set before
# any "from app..." import below.
#
# We set every value explicitly (instead of using the developer's .env file)
# so the tests behave the same on every laptop and in CI. For example, if
# someone has SESSION_HTTPS_ONLY=true in their .env, the session cookie would
# never be sent over the plain http:// test client and login tests would fail.
#
# DATABASE_URL is only a placeholder: no test connects to it. The real test
# database URL comes from the postgres_url fixture further down.
os.environ["DATABASE_URL"] = "postgresql+psycopg://unused:unused@localhost:1/unused"
os.environ["SECRET_KEY"] = "test-secret-key-not-used-anywhere-else"
os.environ["TMDB_API_KEY"] = "test-tmdb-key"
os.environ["TURNSTILE_SECRET_KEY"] = "test-turnstile-secret"
os.environ["CORS_ORIGINS"] = "http://localhost:5173,http://localhost:3000"
os.environ["SESSION_HTTPS_ONLY"] = "false"

import numpy as np  
import pandas as pd  
import pytest  
from fakeredis import FakeAsyncRedis, FakeServer  
from redis.exceptions import ConnectionError as RedisConnectionError  
from alembic import command  
from alembic.config import Config  
from httpx import ASGITransport, AsyncClient  
from sqlalchemy import create_engine, text  
from sqlalchemy.orm import sessionmaker  
from testcontainers.postgres import PostgresContainer  

from app.config import settings  
from app.db import Base, get_db  
from app.dependencies import get_import_queue, get_local_catalogue, get_movie_cache, get_tmdb_client  
from app.main import create_app  
from app.rate_limit import limiter  
from app.routers import auth as auth_router  
from app.services import recommender  
from app.services.cache import MovieCache  
from app.services.local_catalogue import LocalCatalogue  
from app.services.tmdb import TmdbError, TmdbNotFoundError  

BACKEND_DIR = Path(__file__).resolve().parents[1]

# Same image as docker-compose.yml, so tests run on the same Postgres
# version (and extensions) as development and production.
POSTGRES_IMAGE = "pgvector/pgvector:pg16"

TEST_USERNAME = "alice"
TEST_EMAIL = "alice@example.com"
TEST_PASSWORD = "correct-horse-battery-staple"

# A tiny pretend TMDB. The keys are TMDB movie ids that the tests use.
# Any other id behaves like a movie TMDB does not know about.
FAKE_TMDB_MOVIES = {
    550: {
        "title": "Fight Club",
        "overview": "An insomniac office worker...",
        "poster_path": "/fight-club.jpg",
        "release_date": "1999-10-15",
    },
    603: {
        "title": "The Matrix",
        "overview": "A computer hacker learns...",
        "poster_path": "/matrix.jpg",
        "release_date": "1999-03-31",
    },
}


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def postgres_url():
    """Start one throwaway Postgres container for the whole test run.

    scope="session" means this runs once, not once per test, because
    starting a container takes a few seconds. The container is deleted
    automatically when the "with" block ends after the last test.
    """
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as postgres:
        database_url = postgres.get_connection_url()
        run_migrations(database_url)
        yield database_url


def run_migrations(database_url):
    """Build the schema with the real Alembic migrations.

    We could call Base.metadata.create_all() instead, but then the tests
    would never notice a broken or missing migration. Running the real
    migrations means every test run also checks that the schema can be
    built from zero, exactly like a fresh deploy does.
    """
    # migrations/env.py reads the database URL from settings, so point
    # settings at the test container before running it.
    settings.DATABASE_URL = database_url

    alembic_config = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.upgrade(alembic_config, "head")


@pytest.fixture(scope="session")
def database_engine(postgres_url):
    engine = create_engine(postgres_url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def session_factory(database_engine):
    """Creates database sessions the same way app/db.py does, but for the test database."""
    return sessionmaker(bind=database_engine, autoflush=False, autocommit=False)


@pytest.fixture
def db_session(session_factory):
    """A database session for tests that want to look at rows directly.

    Use it to check what the API really saved, for example "there is
    exactly one user called alice", instead of trusting the response.
    """
    session = session_factory()
    yield session
    session.close()


@pytest.fixture(autouse=True)
def clean_database(database_engine):
    """Empty every table after each test, so no test sees another test's data.

    autouse=True means every test gets this without asking for it.
    Everything after "yield" runs once the test has finished, even if it failed.
    """
    yield

    table_names = []
    for table in Base.metadata.sorted_tables:
        table_names.append(table.name)
    all_tables = ", ".join(table_names)

    # RESTART IDENTITY resets auto-increment ids so every test starts from 1.
    # CASCADE clears rows that point at each other through foreign keys.
    with database_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {all_tables} RESTART IDENTITY CASCADE"))


# ---------------------------------------------------------------------------
# Fakes for things outside our code
# ---------------------------------------------------------------------------


class FakeTmdbClient:
    """Has the same methods as app.services.tmdb.TmdbClient, but no network.

    Every call is written down in self.calls, so a test can check what the
    API asked TMDB for. Set is_down = True to pretend TMDB is broken.
    """

    def __init__(self):
        self.calls = []
        self.is_down = False
        # Lowercase query -> the "results" list search() returns for it.
        # Queries not listed here get the usual one-movie list.
        self.search_results_by_query = {}

    def record_call(self, name, *arguments):
        self.calls.append((name, *arguments))
        if self.is_down:
            raise TmdbError("pretend TMDB is down")

    def fake_movie_list(self, page):
        return {"page": page, "results": [{"id": 550, "title": "Fight Club"}]}

    async def get_popular(self, page=1):
        self.record_call("popular", page)
        return self.fake_movie_list(page)

    async def get_now_playing(self, page=1):
        self.record_call("now_playing", page)
        return self.fake_movie_list(page)

    async def discover_by_genre(self, genre_id, page=1):
        self.record_call("discover", genre_id, page)
        return self.fake_movie_list(page)

    async def search(self, query, page=1):
        self.record_call("search", query, page)
        lowercase_query = query.strip().lower()
        if lowercase_query in self.search_results_by_query:
            return {"page": page, "results": self.search_results_by_query[lowercase_query]}
        return self.fake_movie_list(page)

    async def get_movie(self, movie_id):
        self.record_call("movie", movie_id)
        if movie_id not in FAKE_TMDB_MOVIES:
            raise TmdbNotFoundError(f"no movie {movie_id}")
        return FAKE_TMDB_MOVIES[movie_id]

    async def get_poster_url(self, movie_id):
        # Recorded, but never raises: the real get_poster_url returns None
        # on failure instead of raising.
        self.calls.append(("poster", movie_id))
        return f"https://image.example/poster-{movie_id}.jpg"


@pytest.fixture
def fake_tmdb_client():
    """A fresh pretend TMDB for each test.

    The app fixture below plugs this same object into the app, so a test
    that also asks for fake_tmdb_client can look at its calls or set is_down.
    """
    return FakeTmdbClient()


@pytest.fixture
def fake_redis_server():
    """A pretend Redis server, empty at the start of every test.

    fakeredis behaves like real Redis (including keys that expire) but
    keeps everything in this Python process, so no Redis has to be running.
    A test can set fake_redis_server.connected = False to pretend Redis is down.
    """
    return FakeServer()


@pytest.fixture
def fake_redis(fake_redis_server):
    """A Redis client for the pretend server. Tests use it to look inside the cache."""
    return FakeAsyncRedis(server=fake_redis_server)


@pytest.fixture
def movie_cache(fake_redis):
    """The real MovieCache code, storing its data in the pretend Redis."""
    return MovieCache(fake_redis)


class FakeImportQueue:
    """Has the same enqueue_import method as app.services.import_queue.ImportQueue.

    Instead of sending the job to Redis it remembers the job id, so a test
    can check what was queued. A test can set is_down = True to pretend
    Redis cannot be reached.
    """

    def __init__(self):
        self.queued_job_ids = []
        self.is_down = False

    async def enqueue_import(self, job_id):
        if self.is_down:
            raise RedisConnectionError("pretend Redis is down")
        self.queued_job_ids.append(job_id)

    async def enqueue_import_after_restart(self, job_id):
        await self.enqueue_import(job_id)


@pytest.fixture
def fake_import_queue():
    return FakeImportQueue()


# A tiny stand-in for top10K-TMDB-movies.csv, with the same columns.
# Every value is text, just like in a real CSV file.
LOCAL_CATALOGUE_ROWS = [
    {
        "id": "550",
        "title": "Fight Club",
        "genre": "Drama",
        "original_language": "en",
        "overview": "An insomniac office worker...",
        "popularity": "60.5",
        "release_date": "1999-10-15",
        "vote_average": "8.4",
        "vote_count": "25000",
    },
    {
        "id": "603",
        "title": "The Matrix",
        "genre": "Action,Science Fiction",
        "original_language": "en",
        "overview": "A computer hacker learns...",
        "popularity": "80.1",
        "release_date": "1999-03-31",
        "vote_average": "8.2",
        "vote_count": "22000",
    },
    {
        "id": "862",
        "title": "Toy Story",
        "genre": "Animation,Comedy,Family",
        "original_language": "en",
        "overview": "Led by Woody, Andy's toys live happily...",
        "popularity": "40.0",
        "release_date": "1995-10-30",
        "vote_average": "8.0",
        "vote_count": "16000",
    },
]


@pytest.fixture
def local_catalogue(tmp_path):
    """A LocalCatalogue loaded from a three-movie CSV, written to a temporary folder.

    Writing a real file (instead of building the catalogue directly) means
    the tests also check the code that reads and converts the CSV.
    tmp_path is a pytest fixture: an empty folder that is deleted later.
    """
    csv_path = tmp_path / "movies.csv"
    column_names = list(LOCAL_CATALOGUE_ROWS[0].keys())

    with open(csv_path, "w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=column_names)
        writer.writeheader()
        for row in LOCAL_CATALOGUE_ROWS:
            writer.writerow(row)

    return LocalCatalogue.from_csv_file(csv_path)


def fake_verify_turnstile_token(token, client_ip):
    return True


@pytest.fixture(autouse=True)
def fake_external_services(monkeypatch):
    """Make sure no test ever calls Cloudflare over the internet.

    Real network calls would make the tests slow, flaky (they fail when
    the network or the other service is down) and would need real API keys.
    (TMDB is replaced differently: see fake_tmdb_client and the app fixture.)

    monkeypatch swaps a function for our fake during one test and puts the
    original back afterwards, automatically.

    Note where we patch: a module that did "from x import f" holds its own
    reference to f, so we replace f in the module that USES it. Patching it
    only in the module that defines it would not affect that router.
    """
    monkeypatch.setattr(auth_router, "verify_turnstile_token", fake_verify_turnstile_token)


@pytest.fixture(autouse=True)
def reset_rate_limits():
    """Forget all request counts before each test.

    The limiter keeps its counts in memory for the whole test run. Without
    this, the sixth test that registers a user would get a 429.
    """
    limiter.reset()


@pytest.fixture
def fake_recommender_data(monkeypatch):
    """Load a tiny hand-made dataset instead of the real pickle files.

    The real files are large, are not in git and take a while to build.
    Seven movies are enough to test the endpoint's logic, and because we
    chose the similarity numbers ourselves we know the right answer.
    """
    movies = pd.DataFrame(
        {
            "id": [1, 2, 3, 4, 5, 6, 7],
            "title": [
                "The Matrix",
                "The Matrix Reloaded",
                "Inception",
                "Blade Runner",
                "Interstellar",
                "Toy Story",
                "Finding Nemo",
            ],
        }
    )

    # Row 0 is "The Matrix". Its scores against every movie, in order.
    # Score 1.0 against itself, which the endpoint must skip.
    similarity = np.array(
        [
            [1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.1],
            [0.9, 1.0, 0.5, 0.5, 0.5, 0.1, 0.1],
            [0.8, 0.5, 1.0, 0.5, 0.9, 0.1, 0.1],
            [0.7, 0.5, 0.5, 1.0, 0.5, 0.1, 0.1],
            [0.6, 0.5, 0.9, 0.5, 1.0, 0.1, 0.1],
            [0.5, 0.1, 0.1, 0.1, 0.1, 1.0, 0.9],
            [0.1, 0.1, 0.1, 0.1, 0.1, 0.9, 1.0],
        ]
    )

    monkeypatch.setattr(recommender, "movies_df", movies)
    monkeypatch.setattr(recommender, "similarity", similarity)
    monkeypatch.setattr(recommender, "movies_list", movies["title"].values)


# ---------------------------------------------------------------------------
# App and HTTP clients
# ---------------------------------------------------------------------------


@pytest.fixture
def app(session_factory, fake_tmdb_client, movie_cache, local_catalogue, fake_import_queue):
    """A fresh app for each test, wired to the test database, the fake TMDB,
    the fake Redis and the small local catalogue.

    dependency_overrides tells FastAPI: wherever an endpoint asks for
    get_db, call our function instead. The endpoint code does not change.
    The same trick replaces the real TMDB client, cache, catalogue and
    import queue with test ones.
    """
    test_app = create_app()

    def get_test_db():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def get_fake_tmdb_client():
        return fake_tmdb_client

    def get_test_movie_cache():
        return movie_cache

    def get_test_local_catalogue():
        return local_catalogue

    def get_fake_import_queue():
        return fake_import_queue

    test_app.dependency_overrides[get_db] = get_test_db
    test_app.dependency_overrides[get_tmdb_client] = get_fake_tmdb_client
    test_app.dependency_overrides[get_movie_cache] = get_test_movie_cache
    test_app.dependency_overrides[get_local_catalogue] = get_test_local_catalogue
    test_app.dependency_overrides[get_import_queue] = get_fake_import_queue
    return test_app


@pytest.fixture
async def client(app):
    """An HTTP client that sends requests straight into the app, in memory.

    No server is started and no port is opened. ASGITransport hands each
    request directly to FastAPI. It also does not run the app's lifespan,
    so the real pickle files are never loaded during tests.

    The client remembers cookies between requests, just like a browser,
    which is how the session cookie from /login reaches later requests.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


@pytest.fixture
async def registered_user(client):
    """Create a user through the real /register endpoint.

    Returns the plain-text details so tests can log in with them.
    """
    user_details = {
        "username": TEST_USERNAME,
        "email": TEST_EMAIL,
        "password": TEST_PASSWORD,
    }
    request_body = dict(user_details)
    request_body["captcha_token"] = "any-token-the-fake-accepts"

    response = await client.post("/api/v1/register", json=request_body)
    # If setup itself fails, stop here with a clear message instead of
    # letting the test fail later for a confusing reason.
    assert response.status_code == 201, response.text
    return user_details


@pytest.fixture
async def logged_in_client(client, registered_user):
    """The same client as `client`, but now holding a logged-in session cookie."""
    login_body = {
        "username": registered_user["username"],
        "password": registered_user["password"],
    }
    response = await client.post("/api/v1/login", json=login_body)
    assert response.status_code == 200, response.text
    return client
