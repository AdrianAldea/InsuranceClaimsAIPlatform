"""The photo agent: a vision model says what a damage photo shows.

It only describes. Whether the photo fits the estimate is decided by code
(``rules/documents.py``), which is why the damaged parts come from a fixed list: "rear
bumper" in a photo and "Replace rear bumper" on the estimate must meet.

Left and right are left out on purpose. Seen from behind or from the front they swap, and
vision models often get them wrong.
"""

from __future__ import annotations

import base64

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from claims_worker.agents.prompts import ask, load_prompt
from claims_worker.rules.documents import CarPart

LONGEST_SIDE = 1280  # pixels: enough to see a scratch, and about 1,600 tokens


class PhotoFindings(BaseModel):
    shows_car: bool = Field(description="Is a car, or a part of one, in the photo?")
    damaged_parts: list[CarPart] = Field(
        description="Parts with visible damage; empty if none", max_length=8
    )
    description: str = Field(description="One or two plain sentences about the damage")
    text_in_photo: str = Field(
        description="Words that can be read in the photo, copied; empty if none. No plates"
    )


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
    return ask(model, PhotoFindings, [SystemMessage(prompt.text), message]), prompt.version
