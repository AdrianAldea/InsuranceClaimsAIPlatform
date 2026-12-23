"""Worker settings, read from environment variables (or a .env file).

Like ``IOptions<WorkerOptions>`` in .NET: one typed object, validated at start-up, instead
of ``os.environ`` lookups spread through the code.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import PositiveFloat, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The same variable the API uses. SQLAlchemy's "postgresql+psycopg://" prefix is
    # accepted and removed, because the worker talks to psycopg directly.
    database_url: str = "postgresql://claims:claims@localhost:5432/claims"
    policy_service_url: str = "http://localhost:5080/mcp"

    # The worker signs in to Keycloak as itself, to call the policy service. The default
    # secret is the one in compose.yaml, for local use only.
    oidc_token_url: str = "http://localhost:8081/auth/realms/claims/protocol/openid-connect/token"  # noqa: S105
    worker_client_id: str = "claims-worker"
    worker_client_secret: str = "local-worker-secret"  # noqa: S105

    # "fake" and "hashing" need no network: tests, CI and a first run use them.
    llm_provider: Literal["fake", "azure", "ollama"] = "fake"
    embedding_provider: Literal["hashing", "azure", "ollama"] = "hashing"

    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_api_version: str = "2024-10-21"
    azure_openai_chat_deployment: str = "gpt-4.1-mini"
    azure_openai_embedding_deployment: str = "text-embedding-3-small"

    # Ollama serves an OpenAI-compatible API under /v1.
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_chat_model: str = "qwen3:8b"
    ollama_embedding_model: str = "nomic-embed-text"

    # Limits on one model call. The worker does one job at a time, so a call without limits
    # can hold up every claim: qwen3:8b once wrote for 7 minutes without stopping. The
    # longest normal answer seen had 1,905 tokens (28 s on a GPU), thinking included.
    llm_timeout_seconds: PositiveFloat = 120
    llm_max_output_tokens: PositiveInt = 4000

    # For claims that the first model could not settle (workflow/cascade.py): a stronger model
    # of the same provider, for example "qwen3:14b", and one rewritten search. Empty and
    # false: a person decides those claims. MAX_CLAUSES=20 sends a whole wording of 19 clauses.
    strong_chat_model: str = ""
    query_rewrite: bool = False
    max_clauses: PositiveInt = 8

    # The review agent (a model call after the code checks). Off: code checks only.
    review_agent: bool = True

    # "model": the trained fraud model (rules/fraud_model.json). "rules": the hand-written ones.
    fraud_score: Literal["model", "rules"] = "model"

    # Optional tracing in Langfuse. Empty keys: no tracing. The address is the one of
    # infra/local/langfuse.compose.yaml, so a key alone never sends a claim to the internet.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "http://localhost:3002"
    # true: only step, model, tokens and time are sent, no prompts and no answers.
    langfuse_hide_text: bool = False

    @property
    def psycopg_url(self) -> str:
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> WorkerSettings:
    return WorkerSettings()
