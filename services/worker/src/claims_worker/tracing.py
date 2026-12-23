"""Records every model call: which step made it, which model, tokens and time.

LangChain calls a *callback handler* around each model call (like a .NET
``DelegatingHandler`` around an ``HttpClient`` request). This one keeps a list that the
runner writes to the ``agent_run`` table after each step, so the handler's screen can show
"Model calls" and you can see what a claim cost.

Langfuse is the same idea as a separate program with its own screen: when
``LANGFUSE_PUBLIC_KEY`` and ``LANGFUSE_SECRET_KEY`` are set, its handler is added next to ours
and every call appears there with its prompt and answer. All jobs of one claim form one
*session*, so a claim that waited for the customer twice still reads as one story. Langfuse
runs on your own PC (infra/local/langfuse.compose.yaml). Without the keys nothing is sent.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult

from claims_worker.settings import WorkerSettings

log = logging.getLogger(__name__)


@dataclass
class ModelCall:
    step: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    duration_ms: int = 0
    ok: bool = True
    error: str | None = None


class ModelCallRecorder(BaseCallbackHandler):
    """Collects one ModelCall per chat-model call. Thread-safe: coverage and fraud run at
    the same time on two threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: dict[uuid.UUID, tuple[ModelCall, float]] = {}
        self._done: list[ModelCall] = []

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: uuid.UUID,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        meta = metadata or {}
        # LangGraph puts the step name in the metadata; LangChain adds the model name.
        call = ModelCall(
            step=str(meta.get("langgraph_node", "unknown")),
            model=str(meta.get("ls_model_name") or serialized.get("name") or "unknown"),
        )
        with self._lock:
            self._open[run_id] = (call, time.perf_counter())

    def on_llm_end(self, response: LLMResult, *, run_id: uuid.UUID, **kwargs: Any) -> None:
        call = self._close(run_id)
        if call is None:
            return
        usage = _usage(response)
        call.input_tokens = usage.get("input_tokens")
        call.output_tokens = usage.get("output_tokens")

    def on_llm_error(self, error: BaseException, *, run_id: uuid.UUID, **kwargs: Any) -> None:
        call = self._close(run_id)
        if call is not None:
            call.ok = False
            call.error = repr(error)[:500]

    def take(self) -> list[ModelCall]:
        """The finished calls since the last take()."""
        with self._lock:
            done, self._done = self._done, []
        return done

    def _close(self, run_id: uuid.UUID) -> ModelCall | None:
        with self._lock:
            entry = self._open.pop(run_id, None)
            if entry is None:
                return None
            call, started = entry
            call.duration_ms = round((time.perf_counter() - started) * 1000)
            self._done.append(call)
            return call


def _usage(response: LLMResult) -> dict[str, int]:
    """Token counts: the message's usage_metadata (LangChain's standard), else llm_output."""
    for generations in response.generations:
        for generation in generations:
            message = getattr(generation, "message", None)
            usage = getattr(message, "usage_metadata", None)
            if usage:
                return {k: int(usage[k]) for k in ("input_tokens", "output_tokens") if k in usage}
    token_usage = (response.llm_output or {}).get("token_usage") or {}
    return {
        "input_tokens": int(token_usage.get("prompt_tokens", 0)),
        "output_tokens": int(token_usage.get("completion_tokens", 0)),
    }


def hide_text(*, data: Any, **_: Any) -> str:
    """Langfuse calls this for every prompt and answer before anything is sent."""
    return "[hidden]"


def trace_metadata(claim_id: str, job_kind: str) -> dict[str, str]:
    """What a run of the graph is called in Langfuse. Names with ``langfuse_`` in front are
    read by its handler; ``claim_id`` is ours."""
    return {
        "claim_id": claim_id,
        "langfuse_session_id": claim_id,
        "langfuse_trace_name": f"claim job: {job_kind}",
    }


def langfuse_handler(settings: WorkerSettings) -> BaseCallbackHandler | None:
    """Langfuse's LangChain handler, or None when Langfuse is not configured."""
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return None
    # Imported only here: loading Langfuse takes time, and most runs do not use it.
    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler

    Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
        base_url=settings.langfuse_base_url,
        mask=hide_text if settings.langfuse_hide_text else None,
    )  # configures the client the handler uses
    log.info("Langfuse tracing on: %s", settings.langfuse_base_url)
    return CallbackHandler(public_key=settings.langfuse_public_key)
