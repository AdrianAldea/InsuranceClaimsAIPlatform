"""Do the photos and the documents fit the claim? Plain code, no model.

A model described each photo and pointed at the facts in each document. The comparison is
done here, so the same findings always give the same result, and each problem can be traced
to a photo or a page. A problem is something to look at, never a reason to refuse: people
photograph one part and forget the other.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal, get_args

CarPart = Literal[
    "front_bumper",
    "rear_bumper",
    "bonnet",
    "boot",
    "roof",
    "windscreen",
    "rear_window",
    "side_window",
    "front_door",
    "rear_door",
    "front_wing",
    "rear_wing",
    "headlight",
    "rear_light",
    "mirror",
    "wheel",
    "sill",
    "grille",
    "interior",
    "other",
]

_SIDE = r"(?:(?:left|right|driver'?s|passenger'?s|n/?s|o/?s)[- ]*)?"
_WORDS: dict[str, str] = {
    "front_bumper": rf"front {_SIDE}bumper",
    "rear_bumper": rf"(?:rear|back) {_SIDE}bumper",
    "bonnet": r"bonnet|hood",
    "boot": r"boot(?: lid)?|tailgate|trunk",
    "roof": r"roof",
    "windscreen": r"windscreen|windshield",
    "rear_window": r"(?:rear|back) (?:window|glass|screen)",
    "side_window": rf"(?:side|door) (?:window|glass)|{_SIDE}(?:front|rear) side window",
    "front_door": rf"front {_SIDE}door|(?:left|right) front door",
    "rear_door": rf"rear {_SIDE}door|(?:left|right) rear door",
    "front_wing": rf"front {_SIDE}(?:wing|fender)|(?:left|right) front (?:wing|fender)",
    "rear_wing": rf"rear {_SIDE}(?:wing|fender|quarter)|(?:left|right) rear (?:wing|fender)",
    "headlight": r"head ?(?:light|lamp)s?",
    "rear_light": rf"(?:rear|tail) {_SIDE}?(?:light|lamp)s?|tail ?(?:light|lamp)s?",
    "mirror": r"mirrors?",
    # Not the steering wheel, and no work that a photo cannot show.
    "wheel": r"(?<!steering )wheels?(?! (?:alignment|balancing|bearing))|rims?|tyres?|tires?",
    "sill": r"sills?",
    "grille": r"grille?s?",
}
_PARTS = {part: re.compile(rf"\b(?:{words})\b", re.IGNORECASE) for part, words in _WORDS.items()}
assert set(_WORDS) | {"interior", "other"} == set(get_args(CarPart))


@dataclass(frozen=True)
class Photo:
    """One photo: what its file says, and what the vision model saw."""

    number: int  # as the handler counts them: photo 1, photo 2
    damaged_parts: tuple[str, ...] = ()
    described: bool = True  # False: the model could not look at it
    shows_car: bool = True
    taken_on: date | None = None
    also_in: str | None = None  # the other claim that has the same photo, such as CLM-1003


@dataclass(frozen=True)
class DocumentChecks:
    problems: tuple[dict[str, str], ...] = ()
    # Parts on the estimate that no photo shows as damaged, with their lines:
    # {"rear bumper": ["L1", "L2"]}. Kept apart from the problems, because at this point
    # nobody knows yet which lines will be paid; see ``unseen_problems``.
    not_in_photos: Mapping[str, list[str]] = field(default_factory=dict)
    # Yes or no, for the fraud score. A signal that nobody could check is left out: the score
    # must not read "unknown" as "fine".
    signals: Mapping[str, bool] = field(default_factory=dict)


def parts_in(text: str) -> set[str]:
    """The parts that an estimate line names. "Labour for bumper replacement" names none: it
    does not say which bumper, so it is not compared."""
    return {part for part, words in _PARTS.items() if words.search(text)}


def readable(part: str) -> str:
    return part.replace("_", " ")


def check_photos(
    lines: Sequence[tuple[str, str]], photos: Sequence[Photo], incident: date
) -> DocumentChecks:
    """Compare the photos with the estimate lines ``(id, description)`` and the incident."""
    problems: list[str] = []
    for photo in photos:
        if photo.described and not photo.shows_car:
            problems.append(f"Photo {photo.number} does not show a car.")
        if photo.taken_on and photo.taken_on < incident:
            problems.append(
                f"Photo {photo.number} was taken on {photo.taken_on}, before the incident on "
                f"{incident} (the date the camera wrote in the file)."
            )
        if photo.also_in:
            problems.append(f"Photo {photo.number} was also sent with claim {photo.also_in}.")

    signals: dict[str, bool] = {}
    if photos:
        signals["photo_before_incident"] = any(
            p.taken_on is not None and p.taken_on < incident for p in photos
        )
        signals["photo_reused"] = any(p.also_in for p in photos)

    damaged = {part for photo in photos for part in photo.damaged_parts}
    unseen: dict[str, list[str]] = {}
    some_part_fits = False
    # "No photo shows it" is only true when the model has looked at every photo.
    if photos and all(photo.described for photo in photos):
        for line_id, description in lines:
            named = parts_in(description)
            if named & damaged:
                some_part_fits = True
            elif named:
                unseen.setdefault(" or ".join(sorted(map(readable, named))), []).append(line_id)
        if unseen or some_part_fits:
            # One part that is not in a photo is normal; this means that nothing fits.
            signals["photo_mismatch"] = not some_part_fits
    return DocumentChecks(
        problems=tuple({"source": "photos", "text": text} for text in problems),
        not_in_photos=unseen,
        signals=signals,
    )


def unseen_problems(
    not_in_photos: Mapping[str, Sequence[str]], not_paid: Collection[str]
) -> list[dict[str, str]]:
    """The parts that no photo shows, without the lines that are not paid anyway."""
    problems = []
    for part, line_ids in not_in_photos.items():
        paid = [line_id for line_id in line_ids if line_id not in not_paid]
        if paid:
            text = f"No photo shows damage to the {part} ({', '.join(paid)})."
            problems.append({"source": "photos", "text": text})
    return problems


def check_incident_date(document: str, stated: str, incident: date) -> str | None:
    """A day of difference is normal for damage found in the morning."""
    try:
        difference = abs((date.fromisoformat(stated) - incident).days)
    except ValueError:
        return None
    if difference <= 1:
        return None
    return f"The {document} says the damage happened on {stated}, the claim says {incident}."
