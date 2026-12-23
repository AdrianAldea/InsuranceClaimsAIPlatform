"""Two small open models for the search experiments, run on the CPU with ONNX Runtime.

* An **embedding model** (``all-MiniLM-L6-v2``) turns one text into one vector. Two texts are
  compared by the angle between their vectors, so clause vectors can be stored beforehand.
* A **cross-encoder** (``ms-marco-MiniLM-L6-v2``) reads the question and one clause together
  and gives one score. More precise, but it must run again for every clause of every question.

ONNX is a file format for trained models, and ONNX Runtime executes it: the same library that
ML.NET uses in C# (``Microsoft.ML.OnnxRuntime``). The files are downloaded once, into
``ml/models/`` (not in git), and checked against a fixed SHA-256 where the source gives one.
"""

from __future__ import annotations

import hashlib
import io
import tarfile
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime
from langchain_core.embeddings import Embeddings
from tokenizers import CompiledTokenizer, Padding, Tokenizer, Truncation

MODELS = Path(__file__).resolve().parents[1] / "models"

# The ONNX build of all-MiniLM-L6-v2 that the Chroma vector database ships to its users.
EMBEDDER_URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
EMBEDDER_SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
RERANKER_URL = "https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2/resolve/main/"
MAX_TOKENS = 512  # what both models can read at once


def _download(url: str) -> bytes:
    print(f"Downloading {url}", flush=True)
    with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310 - fixed https URLs
        data: bytes = response.read()
    return data


def _tokenizer(path: Path, max_tokens: int) -> CompiledTokenizer:
    """Cuts text into the numbers a model reads; every text of a batch gets the same length."""
    tokenizer = Tokenizer.from_file(path)
    tokenizer.truncation = Truncation(max_length=max_tokens)
    tokenizer.padding = Padding()
    return tokenizer.compile()


def _inputs(encoded: Sequence[Any]) -> dict[str, np.ndarray[Any, Any]]:
    return {
        "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
        "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
        "token_type_ids": np.array([e.type_ids for e in encoded], dtype=np.int64),
    }


class MiniLmEmbeddings(Embeddings):
    """all-MiniLM-L6-v2 behind the same interface as the worker's embedding models."""

    def __init__(self) -> None:
        folder = MODELS / "all-MiniLM-L6-v2"
        if not (folder / "model.onnx").exists():
            archive = _download(EMBEDDER_URL)
            if hashlib.sha256(archive).hexdigest() != EMBEDDER_SHA256:
                raise ValueError("The downloaded embedding model is not the expected file")
            folder.mkdir(parents=True, exist_ok=True)
            with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                for name in ("model.onnx", "tokenizer.json"):  # only these, by name
                    member = tar.extractfile(f"onnx/{name}")
                    if member is None:
                        raise ValueError(f"{name} is missing in the download")
                    (folder / name).write_bytes(member.read())
        self._tokenizer = _tokenizer(folder / "tokenizer.json", 256)
        self._session = onnxruntime.InferenceSession(str(folder / "model.onnx"))

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        inputs = _inputs(self._tokenizer.encode_batch(texts))
        tokens = self._session.run(None, inputs)[0]  # one vector per token
        mask = inputs["attention_mask"][..., None]
        vectors = (tokens * mask).sum(axis=1) / mask.sum(axis=1)  # their average
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        return [[float(x) for x in vector] for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class Reranker:
    """Scores (question, clause) pairs; a higher score fits better."""

    def __init__(self) -> None:
        folder = MODELS / "ms-marco-MiniLM-L6-v2"
        for remote, local in (("onnx/model.onnx", "model.onnx"), ("tokenizer.json",) * 2):
            if not (folder / local).exists():
                data = _download(RERANKER_URL + remote)
                folder.mkdir(parents=True, exist_ok=True)
                (folder / local).write_bytes(data)
        self._tokenizer = _tokenizer(folder / "tokenizer.json", MAX_TOKENS)
        self._session = onnxruntime.InferenceSession(str(folder / "model.onnx"))

    def scores(self, question: str, texts: Sequence[str]) -> list[float]:
        inputs = _inputs(self._tokenizer.encode_batch([(question, text) for text in texts]))
        return [float(row[0]) for row in self._session.run(None, inputs)[0]]
