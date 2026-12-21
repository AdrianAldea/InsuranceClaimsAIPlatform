"""A scripted chat model for tests: returns prepared answers in order, offline.

Like a Moq ``Setup(...).Returns(...)`` sequence in .NET. It also records every message
list it received, so a test can check what the agent sent to the model.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, ConfigDict


class ScriptedChatModel(BaseChatModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    answers: list[Any]
    calls: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls.append(list(messages))
        answer = self.answers.pop(0)
        text = answer.model_dump_json() if isinstance(answer, BaseModel) else str(answer)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(text))])

    def with_structured_output(
        self, schema: Any, **kwargs: Any
    ) -> Runnable[LanguageModelInput, Any]:
        def answer(messages: Sequence[BaseMessage]) -> Any:
            self.calls.append(list(messages))
            value = self.answers.pop(0)
            if isinstance(value, Exception):
                raise value  # lets a test simulate a model or network failure
            return value if isinstance(value, schema) else schema.model_validate(value)

        return RunnableLambda(answer)
