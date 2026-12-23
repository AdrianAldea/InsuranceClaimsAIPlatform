"""What the agents share: a prompt file with its version, text from outside marked as data,
and one typed question to a model."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from pydantic import BaseModel

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"


@dataclass(frozen=True)
class Prompt:
    text: str

    @property
    def version(self) -> str:
        """First 12 hex digits of the text's SHA-256, like a short git commit id."""
        return hashlib.sha256(self.text.encode()).hexdigest()[:12]


def load_prompt(name: str) -> Prompt:
    """``load_prompt("coverage")`` reads ``prompts/coverage.md``."""
    return Prompt((PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8"))


def as_data(text: str) -> str:
    """Text from a customer or a document, between the marks that every prompt explains
    ("spotlighting"). The text cannot contain the marks itself, so it cannot end the data
    early and go on as an instruction."""
    return f"<<<\n{text.replace('<<<', '‹‹‹').replace('>>>', '›››')}\n>>>"


def one_line(text: str) -> str:
    """For an estimate line in a list: a line break inside it could look like the end of the
    list and the start of something else."""
    return " ".join(text.replace("<<<", "‹‹‹").replace(">>>", "›››").split())


def ask[Answer: BaseModel](
    model: BaseChatModel,
    answer_type: type[Answer],
    messages: Sequence[BaseMessage],
    prompt: Prompt,
) -> Answer:
    """One model call whose answer must fit ``answer_type``; anything else is an error.

    ``[Answer: BaseModel]`` is a generic method, like ``Answer Ask<Answer>(...)`` with
    ``where Answer : BaseModel`` in C#. Some models return the parsed object and some a
    plain dict, so a dict is validated here. The version of ``prompt`` goes along as metadata,
    so Langfuse can compare the calls before and after a prompt change.
    """
    raw = model.with_structured_output(answer_type).invoke(
        list(messages), config={"metadata": {"prompt_version": prompt.version}}
    )
    return raw if isinstance(raw, answer_type) else answer_type.model_validate(raw)
