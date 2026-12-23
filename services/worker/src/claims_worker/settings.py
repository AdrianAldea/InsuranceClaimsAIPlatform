"""Worker settings, read from environment variables (or a .env file).

Like ``IOptions<WorkerOptions>`` in .NET: one typed object, validated at start-up, instead
of ``os.environ`` lookups spread through the code.
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, PositiveFloat, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict

NonNegativeDecimal = Annotated[Decimal, Field(ge=0)]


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
    # Its answer is short. When the model does not stop by itself, the claim waits less long.
    review_agent: bool = True
    review_max_output_tokens: PositiveInt = 2000
    review_thinking: bool = False  # True: five times slower, and more answers are cut off

    # "model": the trained fraud model (rules/fraud_model.json). "rules": the hand-written ones.
    fraud_score: Literal["model", "rules"] = "model"

    # The photo agent: a second model that can see. With Azure, the chat model does both.
    # A photo needs a short answer, and this model tends to repeat itself when it has room.
    photo_agent: bool = True
    ollama_vision_model: str = "qwen3-vl:8b-instruct"
    photo_max_output_tokens: PositiveInt = 900

    # Uploaded files: the folder (a Docker volume) that the API writes to.
    files_dir: str = ".files"
    # The scan reader, its own container (see documents/docling.py). Empty: scans are not read.
    docling_url: str = ""
    docling_timeout_seconds: PositiveFloat = 300

    # The classifier for hidden instructions (see documents/guard.py). Empty: fixed phrases
    # only. The SHA-256 pins the exact files; change them together with the model.
    guard_model: str = ""
    guard_revision: str = "e06f9626dc214338093993e1ac7a6bc687b1a555"  # the commit on the Hub
    guard_file: str = "onnx/model_quantized.onnx"
    guard_file_sha256: str = "5e4511b71f5010358ea714c3dd829187f3c11f3dbbf7f59bf5746b74ed804ef7"
    guard_tokenizer_sha256: str = "d7b0f29200689f4cfd05500ca27aefde6b640efed487b8d9f8f7005beeac61b1"
    # Low on purpose. Of 28 claims, 8 documents and every policy clause, one harmless text scored
    # above 0.06. The same planted order scored 0.22 to 0.62, depending on the lines around it.
    # A false alarm costs a look at the document; a missed order reaches the agents.
    guard_threshold: float = 0.2
    models_dir: str = ""  # where the classifier is kept; empty: Hugging Face's own folder

    # What the model calls cost (see prices.py). Azure: US dollars per million tokens, from
    # your price list. Ollama: what your PC costs per hour while it works.
    llm_usd_per_million_input_tokens: NonNegativeDecimal | None = None
    llm_usd_per_million_output_tokens: NonNegativeDecimal | None = None
    ollama_usd_per_hour: NonNegativeDecimal = Decimal("0")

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
