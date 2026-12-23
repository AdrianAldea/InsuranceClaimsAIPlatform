"""The photo agent: a vision model says what a damage photo shows.

It only describes. Whether the photo fits the estimate is decided by code
(``rules/documents.py``), which is why the parts come from a fixed list: "rear bumper" in a
photo and "Replace rear bumper" on the estimate must meet.

Each photo gets several short questions, because one long answer was wrong in more ways:

1. **Which words are in it?** Code looks for orders to the software in them. A photo with such a
   note is left to a person, so the questions below are not asked.
2. **What is the state of each part?** One fixed field for each part. In a free list the model
   named the side window nine times and had no room left for the dented door.
3. **A second look at each part that seems damaged**, without the first answer. Next to real
   damage the model also calls whole parts damaged; asked about that part alone, it often says
   "none". Only the parts that it calls damaged twice count.

Left and right are left out on purpose. Seen from behind or from the front they swap, and
vision models often get them wrong.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any, Literal, get_args

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, create_model

from claims_worker.agents.prompts import Prompt, ask, load_prompt
from claims_worker.rules.documents import CarPart, readable

LONGEST_SIDE = 1280  # pixels: enough to see a scratch, and about 1,600 tokens

State = Literal["not_in_photo", "whole", "damaged", "missing", "not_sure"]
PARTS: list[CarPart] = [part for part in get_args(CarPart) if part != "other"]
# A class with one required field for each part, made while the program starts, because the list
# of parts already stands in rules/documents.py. In C# you would need a source generator.
_FIELDS: dict[str, Any] = dict.fromkeys(PARTS, (State, ...))
PartStates = create_model("PartStates", **_FIELDS)


class PhotoWords(BaseModel):
    text: str = Field(
        description="All words in the photo, copied; empty if there are none", max_length=600
    )


class PhotoAnswer(BaseModel):
    shows_car: bool = Field(description="Is a car, or a part of one, in the photo?")
    description: str = Field(description="One or two plain sentences about the damage")
    parts: PartStates


class SecondLook(BaseModel):
    """``shape`` comes first: a model writes from left to right, so it looks before it decides.
    Only the difference between damage and none is used. The kind is often wrong."""

    shape: str = Field(
        description="What the edges and the surface of this part look like", max_length=120
    )
    damage: Literal[
        "none", "dented", "cracked", "scratched", "broken", "hangs_loose", "missing", "cannot_tell"
    ]


@dataclass(frozen=True)
class PhotoFindings:
    """What the platform keeps of it, in ``claim_file.photo``."""

    shows_car: bool
    damaged_parts: list[CarPart]
    description: str


def read_words(model: BaseChatModel, jpeg: bytes) -> str:
    """The words on a note or a sign in the photo. Only for the check for orders: they are not
    stored, because they can be somebody's number plate."""
    words = _ask(
        model, PhotoWords, load_prompt("photo_words"), "Copy the words in this photo.", jpeg
    )
    return words.text


def describe_photo(model: BaseChatModel, jpeg: bytes) -> tuple[PhotoFindings, str]:
    """What the photo shows, and the version of the prompts."""
    first, second = load_prompt("photos"), load_prompt("photo_part")
    answer = _ask(model, PhotoAnswer, first, "Describe the damage in this photo.", jpeg)
    states = answer.parts.model_dump()
    named = [part for part in PARTS if states[part] in ("damaged", "missing")]
    damaged = [part for part in named if _is_damaged(model, second, part, jpeg)]
    # The description was written before the second look, so it can name a part that is whole.
    description = answer.description if damaged == named else ""
    version = Prompt(first.text + second.text).version
    return PhotoFindings(answer.shows_car, damaged, description), version


def _is_damaged(model: BaseChatModel, prompt: Prompt, part: CarPart, jpeg: bytes) -> bool:
    question = f"Look at the {readable(part)} of this car."
    return _ask(model, SecondLook, prompt, question, jpeg).damage not in ("none", "cannot_tell")


def _ask[Answer: BaseModel](
    model: BaseChatModel, answer_type: type[Answer], prompt: Prompt, question: str, jpeg: bytes
) -> Answer:
    url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    message = HumanMessage(
        [{"type": "text", "text": question}, {"type": "image_url", "image_url": {"url": url}}]
    )
    return ask(model, answer_type, [SystemMessage(prompt.text), message], prompt)
