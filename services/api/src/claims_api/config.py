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

    # Sign-in (Keycloak). The issuer is the address people's browsers use, and it is written
    # inside every token. The API itself reads the public keys from Keycloak directly: inside
    # Docker, "localhost:3000" would be the API's own container.
    oidc_issuer: str = "http://localhost:3000/auth/realms/claims"
    oidc_jwks_url: str = "http://localhost:8081/auth/realms/claims/protocol/openid-connect/certs"
    oidc_audience: str = "claims-api"


@lru_cache
def get_settings() -> Settings:
    """Read settings once and reuse them, like a singleton in dependency injection."""
    return Settings()
