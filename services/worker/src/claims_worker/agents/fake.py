"""A scripted chat model for tests: returns prepared answers in order, offline.

Like a Moq ``Setup(...).Returns(...)`` sequence in .NET. It also records every message
list it received, so a test can check what the agent sent to the model.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.messages.ai import UsageMetadata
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
        if isinstance(answer, BaseException):
            raise answer  # lets a test simulate a model or network failure, or a stopped worker
        if isinstance(answer, BaseModel):
            text = answer.model_dump_json()
        elif isinstance(answer, dict | list):
            text = json.dumps(answer)
        else:
            text = str(answer)
        # Rough token counts (4 characters a token), so the "Model calls" table has numbers.
        prompt = sum(len(str(m.content)) for m in messages)
        usage = UsageMetadata(
            input_tokens=prompt // 4,
            output_tokens=len(text) // 4,
            total_tokens=(prompt + len(text)) // 4,
        )
        message = AIMessage(text, usage_metadata=usage)
        return ChatResult(generations=[ChatGeneration(message=message)])

    def with_structured_output(
        self, schema: Any, **kwargs: Any
    ) -> Runnable[LanguageModelInput, Any]:
        # Through the normal model call (so callbacks such as the recorder see it), then
        # parsed into the schema, like a real model's structured output.
        def parse(message: BaseMessage) -> Any:
            return schema.model_validate_json(str(message.content))

        return self | RunnableLambda(parse)
