"""The photo agent: a vision model says what a damage photo shows.

It only describes. Whether the photo fits the estimate is decided by code
(``rules/documents.py``), which is why the parts come from a fixed list: "rear bumper" in a
photo and "Replace rear bumper" on the estimate must meet.

The model goes through the parts that it can see and gives each a state. When it was asked
only for the damaged parts, it also named whole ones next to the damage, such as the boot above
a broken bumper: a list of damage has no place to say "this part is fine".

Left and right are left out on purpose. Seen from behind or from the front they swap, and
vision models often get them wrong.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from claims_worker.agents.prompts import ask, load_prompt
from claims_worker.rules.documents import CarPart

LONGEST_SIDE = 1280  # pixels: enough to see a scratch, and about 1,600 tokens


class PartSeen(BaseModel):
    part: CarPart
    seen: str = Field(description="What you see on this part, in a few words", max_length=100)
    state: Literal["normal", "damaged", "missing", "not_sure"]


class PhotoAnswer(BaseModel):
    """What the model must return. ``seen`` comes before ``state``: first look, then decide."""

    shows_car: bool = Field(description="Is a car, or a part of one, in the photo?")
    parts: list[PartSeen] = Field(description="Each part in the photo once", max_length=12)
    description: str = Field(description="One or two plain sentences about the damage")
    text_in_photo: str = Field(
        description="Words that can be read in the photo, copied; empty if none. No plates"
    )


@dataclass(frozen=True)
class PhotoFindings:
    """What the platform keeps of it, in ``claim_file.photo``."""

    shows_car: bool
    damaged_parts: list[CarPart]
    description: str
    text_in_photo: str


def describe_photo(model: BaseChatModel, jpeg: bytes) -> tuple[PhotoFindings, str]:
    """What the photo shows, and the version of the prompt."""
    prompt = load_prompt("photos")
    url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    message = HumanMessage(
        [
            {"type": "text", "text": "Describe the damage in this photo."},
            {"type": "image_url", "image_url": {"url": url}},
        ]
    )
    answer = ask(model, PhotoAnswer, [SystemMessage(prompt.text), message], prompt)
    # A dict keeps the order and each part once: a model can name the left and the right wing.
    damaged = dict.fromkeys(p.part for p in answer.parts if p.state in ("damaged", "missing"))
    findings = PhotoFindings(
        answer.shows_car, list(damaged), answer.description, answer.text_in_photo
    )
    return findings, prompt.version
