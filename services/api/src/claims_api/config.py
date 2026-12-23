"""Settings read from environment variables (or a .env file during development).

``pydantic-settings`` fills each field from an environment variable with the same name,
case-insensitive, and validates its type. This is the Python counterpart of binding a
configuration section to a class with ``IOptions<T>``.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # postgresql+psycopg:// tells SQLAlchemy to use the psycopg 3 driver.
    database_url: str = "postgresql+psycopg://claims:claims@localhost:5432/claims"
    # Uploaded files. In Docker this is a volume that the worker shares.
    files_dir: str = ".files"


@lru_cache
def get_settings() -> Settings:
    """Read settings once and reuse them, like a singleton in dependency injection."""
    return Settings()
