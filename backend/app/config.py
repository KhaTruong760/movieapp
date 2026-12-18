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

    # Secret key for Cloudflare Turnstile, the CAPTCHA on the register page.
    # The matching public site key goes in the frontend as VITE_TURNSTILE_SITE_KEY.
    TURNSTILE_SECRET_KEY: str

    # Where the Redis cache lives. The default suits a backend running on
    # your laptop with the compose Redis; docker-compose sets its own value.
    # Not required: if Redis is unreachable the API still works, uncached.
    REDIS_URL: str = "redis://localhost:6379/0"

    # Comma-separated list of frontend origins that may call the API with
    # cookies. The defaults cover the Vite dev server and the Docker frontend.
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"

    # When true, the browser only sends the session cookie over HTTPS.
    # Keep it false for local http://localhost development, true in production.
    SESSION_HTTPS_ONLY: bool = False

    def get_cors_origins(self) -> list[str]:
        """Turn the CORS_ORIGINS string into a clean list of origins."""
        origins = []
        for origin in self.CORS_ORIGINS.split(","):
            origin = origin.strip()
            if origin:
                origins.append(origin)
        return origins


settings = Settings()
