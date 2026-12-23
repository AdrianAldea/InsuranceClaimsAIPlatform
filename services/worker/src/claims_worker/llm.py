"""One place that creates the chat model and the embedding model.

The rest of the code only sees LangChain's interfaces (``BaseChatModel`` and
``Embeddings``), the way .NET code depends on ``IChatClient`` and ``IEmbeddingGenerator``
from Microsoft.Extensions.AI. Which provider stands behind them is a setting:

* ``azure``: Azure OpenAI, the production choice in the plan.
* ``ollama``: a model on your own PC, through Ollama's OpenAI-compatible API. Free, private.
* ``fake`` / ``hashing``: no network at all. Tests and CI use these, so they never cost
  money and always give the same answer.

Every call has two limits, from the settings: ``LLM_TIMEOUT_SECONDS`` (like
``HttpClient.Timeout``) and, for chat, ``LLM_MAX_OUTPUT_TOKENS``. The second one matters
because a model can repeat itself without end; it then stops with an error, not an answer.
"""

from __future__ import annotations

import hashlib
import math
import re

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_openai import AzureChatOpenAI, AzureOpenAIEmbeddings, ChatOpenAI, OpenAIEmbeddings
from openai import (
    APIConnectionError,
    APITimeoutError,
    LengthFinishReasonError,
    NotFoundError,
)
from pydantic import SecretStr

from claims_worker.settings import WorkerSettings

# The OpenAI client sends a failed request again by itself, twice, and each try gets the full
# time limit: 3 x 120 s. The workflow already repeats a failed step and a failed job, so for
# the model on your own PC the client does not. Azure keeps the client's default, because
# "too many requests, wait a moment" is a normal answer there.
OLLAMA_CLIENT_RETRIES = 0

UNREACHABLE = "the model could not be reached"

_WORD = re.compile(r"[a-z0-9]+")
# Very common words carry no meaning for search, so the hashing embedder skips them.
_STOP_WORDS = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the this to was "
    "were will with we you your our not no any all".split()
)


def _stem(word: str) -> str:
    """Cut a few English endings so that "parked" and "parking" meet "park"."""
    for ending in ("ing", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


class HashingEmbeddings(Embeddings):
    """A deterministic embedder that needs no model and no network.

    Each word (and each pair of neighbouring words) is hashed to one of ``size`` positions
    in the vector. Texts that share words point in similar directions, so cosine distance
    works, but it knows nothing about synonyms: "windscreen" and "windshield" are
    unrelated to it. That is fine for tests and CI, which check the plumbing; real
    meaning comes from a real embedding model.
    """

    def __init__(self, size: int = 512) -> None:
        self.size = size

    @property
    def model_id(self) -> str:
        return f"hashing-v1-{self.size}"

    def _features(self, text: str) -> list[tuple[str, float]]:
        words = [_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP_WORDS]
        pairs = [f"{a} {b}" for a, b in zip(words, words[1:], strict=False)]
        return [(w, 1.0) for w in words] + [(p, 0.5) for p in pairs]

    def embed_query(self, text: str) -> list[float]:
        vector = [0.0] * self.size
        for feature, weight in self._features(text):
            # blake2b, not hash(): Python's hash() changes on every run.
            digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.size
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign * weight
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]


def embedding_model_id(settings: WorkerSettings) -> str:
    """The name stored next to every vector, so vectors of two models are never mixed."""
    match settings.embedding_provider:
        case "hashing":
            return HashingEmbeddings().model_id
        case "azure":
            return f"azure:{settings.azure_openai_embedding_deployment}"
        case "ollama":
            return f"ollama:{settings.ollama_embedding_model}"


def get_embeddings(settings: WorkerSettings) -> Embeddings:
    match settings.embedding_provider:
        case "hashing":
            return HashingEmbeddings()
        case "azure":
            # Embedding classes take their field names, not the short aliases.
            return AzureOpenAIEmbeddings(
                azure_endpoint=settings.azure_openai_endpoint,
                deployment=settings.azure_openai_embedding_deployment,
                openai_api_version=settings.azure_openai_api_version,
                openai_api_key=SecretStr(settings.azure_openai_api_key),
                request_timeout=settings.llm_timeout_seconds,
            )
        case "ollama":
            return OpenAIEmbeddings(
                openai_api_base=settings.ollama_base_url,
                model=settings.ollama_embedding_model,
                openai_api_key=SecretStr("ollama"),  # Ollama ignores the key, the client needs one
                # Ollama takes plain text; skip OpenAI's tokenizer-based splitting.
                check_embedding_ctx_length=False,
                request_timeout=settings.llm_timeout_seconds,
                max_retries=OLLAMA_CLIENT_RETRIES,
            )


def get_strong_chat_model(settings: WorkerSettings) -> BaseChatModel | None:
    """The second model of the cascade, or None when ``STRONG_CHAT_MODEL`` is empty."""
    if not settings.strong_chat_model:
        return None
    return get_chat_model(settings, settings.strong_chat_model)


def get_chat_model(
    settings: WorkerSettings, name: str | None = None, *, thinking: bool = True
) -> BaseChatModel:
    """The chat model for agents. ``temperature=0``: the same claim should get the same answer.

    ``name`` replaces the model from the settings: an Ollama model or an Azure deployment.
    ``thinking=False``: a model on Ollama that can think first, such as qwen3, answers at once.
    """
    match settings.llm_provider:
        case "azure":
            return AzureChatOpenAI(
                azure_endpoint=settings.azure_openai_endpoint,
                azure_deployment=name or settings.azure_openai_chat_deployment,
                api_version=settings.azure_openai_api_version,
                api_key=SecretStr(settings.azure_openai_api_key),
                temperature=0,
                timeout=settings.llm_timeout_seconds,
                max_tokens=settings.llm_max_output_tokens,
            )
        case "ollama":
            return ChatOpenAI(
                base_url=settings.ollama_base_url,
                model=name or settings.ollama_chat_model,
                api_key=SecretStr("ollama"),
                temperature=0,
                timeout=settings.llm_timeout_seconds,
                max_tokens=settings.llm_max_output_tokens,
                max_retries=OLLAMA_CLIENT_RETRIES,
                reasoning_effort=None if thinking else "none",
            )
        case "fake":
            raise ValueError(
                "LLM_PROVIDER=fake has no general chat model. Tests pass a scripted model "
                "to the agent directly; set LLM_PROVIDER=azure or ollama to run agents."
            )


def get_review_model(settings: WorkerSettings) -> BaseChatModel | None:
    """The chat model for the review agent, or None when it is off. It answers small questions
    and writes its evidence first, so it does not need to think before that."""
    if not settings.review_agent:
        return None
    limit = {"llm_max_output_tokens": settings.review_max_output_tokens}
    return get_chat_model(settings.model_copy(update=limit), thinking=settings.review_thinking)


def get_vision_model(settings: WorkerSettings) -> BaseChatModel | None:
    """The model that looks at photos, or None when the photo agent is switched off."""
    if not settings.photo_agent:
        return None
    changes = {
        "ollama_chat_model": settings.ollama_vision_model,
        "llm_max_output_tokens": settings.photo_max_output_tokens,
    }
    return get_chat_model(settings.model_copy(update=changes))


def is_unreachable(error: Exception) -> bool:
    """The model server does not run, so nothing else would work now either: try later.
    Unlike a time-out or a bad answer, which belong to the one call."""
    return isinstance(error, APIConnectionError) and not isinstance(error, APITimeoutError)


def is_not_there(error: Exception) -> bool:
    """For the evals: no server, or it does not have this model ("ollama pull" was forgotten).
    That says nothing about how good the answers are, so it must not count as wrong ones."""
    return is_unreachable(error) or isinstance(error, NotFoundError)


def describe_failure(error: Exception) -> str:
    """Why a model call failed, in words for the claims handler.

    The technical error stays in the worker's log and in the "Model calls" table.
    """
    match error:
        case APITimeoutError():  # before APIConnectionError: it is a kind of connection error
            return "it gave no answer within the time limit"
        case LengthFinishReasonError():
            return "its answer became too long and was cut off"
        case APIConnectionError():
            return UNREACHABLE
        case _:
            return "the model call failed"
