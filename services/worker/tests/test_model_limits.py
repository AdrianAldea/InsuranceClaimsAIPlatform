"""One model call must never hold up the queue.

Found on a real PC: qwen3:8b wrote 40,960 tokens for one review, 7 minutes long, while
every other claim waited. The first tests use a real HTTP server instead of the scripted
model, because the limits live in the HTTP client.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_openai import AzureChatOpenAI
from openai import APIConnectionError, APITimeoutError, LengthFinishReasonError
from openai.types.chat import ChatCompletion
from workflow_helpers import COVERED, claim, intake_answer, problems, reviewed_run

from claims_worker.agents.review import ReviewResult
from claims_worker.llm import describe_failure, get_chat_model, get_review_model
from claims_worker.settings import WorkerSettings

REQUEST: Any = SimpleNamespace(headers={})  # OpenAI's errors want the request that failed


class FakeOllama:
    """Records each request, waits ``delay`` seconds, then sends an answer that was cut off
    because it reached the output limit."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.delay = 0.0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                fake.requests.append(
                    json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                )
                time.sleep(fake.delay)
                message = {"role": "assistant", "content": '{"statements": ['}
                body = json.dumps(
                    {
                        "id": "x",
                        "object": "chat.completion",
                        "created": 0,
                        "model": "m",
                        "choices": [{"index": 0, "message": message, "finish_reason": "length"}],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    }
                ).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except ConnectionError:
                    pass  # the client stopped waiting, which is what the test is about

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"


@pytest.fixture
def ollama() -> Iterator[FakeOllama]:
    fake = FakeOllama()
    threading.Thread(target=fake.server.serve_forever, daemon=True).start()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def ask_ollama(url: str, **limits: Any) -> Any:
    settings = WorkerSettings(llm_provider="ollama", ollama_base_url=url, **limits)
    return get_chat_model(settings).with_structured_output(ReviewResult).invoke("Review this.")


def test_ollama_is_told_to_stop_at_the_output_limit(ollama: FakeOllama) -> None:
    with pytest.raises(LengthFinishReasonError):  # half an answer is an error, not an answer
        ask_ollama(ollama.url)
    assert ollama.requests[0]["max_completion_tokens"] == 4000


def test_a_slow_call_is_stopped_and_not_sent_again(ollama: FakeOllama) -> None:
    ollama.delay = 1.0
    started = time.perf_counter()
    with pytest.raises(APITimeoutError):
        ask_ollama(ollama.url, llm_timeout_seconds=0.2)
    assert time.perf_counter() - started < 0.9
    assert len(ollama.requests) == 1  # the client's own retries would triple the wait


def test_only_the_reviewer_answers_without_thinking(ollama: FakeOllama) -> None:
    settings = WorkerSettings(llm_provider="ollama", ollama_base_url=ollama.url)
    for model in (get_chat_model(settings), get_review_model(settings)):
        assert model is not None
        with pytest.raises(LengthFinishReasonError):
            model.with_structured_output(ReviewResult).invoke("Review this.")
    [chat, review] = ollama.requests
    assert "reasoning_effort" not in chat
    assert (review["reasoning_effort"], review["max_completion_tokens"]) == ("none", 2000)


def test_azure_has_the_same_limits() -> None:
    model = get_chat_model(
        WorkerSettings(
            llm_provider="azure",
            azure_openai_endpoint="https://example.openai.azure.com",
            azure_openai_api_key="test",
        )
    )
    assert isinstance(model, AzureChatOpenAI)
    assert (model.request_timeout, model.max_tokens) == (120, 4000)


def cut_off() -> Exception:
    answer = ChatCompletion(id="x", choices=[], created=0, model="m", object="chat.completion")
    return LengthFinishReasonError(completion=answer)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (lambda: APITimeoutError(request=REQUEST), "it gave no answer within the time limit"),
        (cut_off, "its answer became too long and was cut off"),
        (lambda: APIConnectionError(request=REQUEST), "the model could not be reached"),
        (lambda: ValueError("Traceback, tokens=40960"), "the model call failed"),
    ],
)
def test_the_handler_reads_a_reason_not_an_error_message(
    error: Callable[[], Exception], reason: str, wordings_loaded: str
) -> None:
    assert describe_failure(error()) == reason
    run = reviewed_run([intake_answer(), COVERED], [error()], wordings_loaded)
    assert run.go(claim()) == {"type": "approval", "role": "handler"}  # not blocked
    assert problems(run) == [
        {
            "source": "open_point",
            "text": f"Not reviewed by the model: {reason}. "
            "Check the coverage answer and the lines not paid yourself.",
        }
    ]
