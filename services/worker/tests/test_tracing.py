"""What Langfuse gets to see. Its own handler is not tested here, only what we hand to it."""

from __future__ import annotations

from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver
from workflow_helpers import COVERED, claim, context, intake_answer

from claims_worker.agents.prompts import load_prompt
from claims_worker.settings import WorkerSettings
from claims_worker.tracing import ModelCallRecorder, hide_text, langfuse_handler, trace_metadata
from claims_worker.workflow.graph import build_graph


class Tracer(BaseCallbackHandler):
    """Keeps the metadata of every model call, as Langfuse's handler does."""

    def __init__(self) -> None:
        self.seen: list[dict[str, Any]] = []

    def on_chat_model_start(self, *args: Any, metadata: Any = None, **kwargs: Any) -> None:
        self.seen.append(metadata)


def test_every_model_call_names_its_claim_and_its_prompt(wordings_loaded: str) -> None:
    ctx, _ = context([intake_answer(), COVERED], wordings_loaded)
    recorder, tracer = ModelCallRecorder(), Tracer()
    build_graph(InMemorySaver()).invoke(
        claim(),
        {
            "configurable": {"thread_id": "1"},
            "callbacks": [recorder, tracer],
            "metadata": trace_metadata("claim-1", "start"),
        },
        context=ctx,
    )
    # One session per claim: a claim that waited for the customer still reads as one story.
    assert {call["langfuse_session_id"] for call in tracer.seen} == {"claim-1"}
    assert [call["prompt_version"] for call in tracer.seen] == [
        load_prompt("intake").version,
        load_prompt("coverage").version,
    ]
    # Our own record of the calls still works next to it.
    assert [call.step for call in recorder.take()] == ["intake", "coverage"]


def test_nothing_is_sent_without_keys() -> None:
    assert langfuse_handler(WorkerSettings()) is None


def test_the_default_address_is_this_computer() -> None:
    """A key alone must not send a claim to the internet."""
    assert WorkerSettings().langfuse_base_url.startswith("http://localhost:")


def test_text_can_be_hidden() -> None:
    assert hide_text(data={"role": "user", "content": "I hit a wall"}) == "[hidden]"
