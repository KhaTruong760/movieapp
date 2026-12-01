from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Local development keeps its variables in the .env file at the repo root.
# In Docker the variables come from docker-compose, and this file does not
# exist inside the container, which is fine: missing env files are skipped.
REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"


class Settings(BaseSettings):
    """Application configuration, read from environment variables.

    Fields without a default are required. If any of them is missing,
    creating Settings() raises a ValidationError, so the app refuses to
    start instead of failing later on the first request.
    """

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        # The .env file also holds POSTGRES_* values for docker-compose,
        # which the backend does not use.
        extra="ignore",
    )

    DATABASE_URL: str
    SECRET_KEY: str
    TMDB_API_KEY: str


settings = Settings()
