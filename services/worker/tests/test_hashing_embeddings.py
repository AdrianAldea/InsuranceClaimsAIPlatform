"""The offline embedder used by tests and CI."""

import math

from claims_worker.llm import HashingEmbeddings


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_same_text_same_vector_and_unit_length() -> None:
    embedder = HashingEmbeddings()
    first = embedder.embed_query("Damage to your parked car")
    assert first == HashingEmbeddings().embed_query("Damage to your parked car")
    assert len(first) == 512
    assert math.isclose(math.sqrt(sum(v * v for v in first)), 1.0)


def test_texts_with_shared_words_are_closer() -> None:
    embedder = HashingEmbeddings()
    query = embedder.embed_query("someone hit my car while it was parked")
    parked = embedder.embed_query("Collision while parked: damage caused while your car is parked")
    hail = embedder.embed_query("Hail, storm and flood damage")
    assert cosine(query, parked) > cosine(query, hail)


def test_empty_text_gives_a_zero_vector() -> None:
    assert set(HashingEmbeddings().embed_query("the and of")) == {0.0}
