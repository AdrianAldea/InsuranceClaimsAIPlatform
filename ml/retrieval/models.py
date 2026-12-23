"""Two open models for the search experiments, run on the CPU with ONNX Runtime.

* An **embedding model** (``all-MiniLM-L6-v2``) turns one text into one vector. Two texts are
  compared by the angle between their vectors, so clause vectors can be stored beforehand.
* A **cross-encoder** (``bge-reranker-v2-m3``) reads the question and one clause together and
  gives one score. More precise, but it must run again for every clause of every question. This
  one is large (2.3 GB) and reads many languages, Romanian too.

ONNX is a file format for trained models, and ONNX Runtime executes it: the same library that
ML.NET uses in C# (``Microsoft.ML.OnnxRuntime``). The files are downloaded once, into
``ml/models/`` (not in git), and checked against a fixed SHA-256.
"""

from __future__ import annotations

import hashlib
import shutil
import tarfile
import urllib.request
import zipfile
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
# BAAI's model (Apache 2.0) as ONNX, from the model library of AWS's Deep Java Library.
RERANKER_URL = (
    "https://djl-ai.s3.amazonaws.com/mlrepo/model/nlp/text_classification/ai/djl/huggingface/"
    "onnxruntime/BAAI/bge-reranker-v2-m3/0.0.1/bge-reranker-v2-m3.zip"
)
RERANKER_SHA256 = "8b41a4e5f6c0309ec0057ff105df05a909035b2e962d1dd499590ef0c40dc33f"


def _download(url: str, sha256: str, folder: Path) -> Path:
    """The archive on disk, not in memory: the larger one has 2.3 GB."""
    print(f"Downloading {url}", flush=True)
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / "download.tmp"
    with (
        urllib.request.urlopen(url, timeout=120) as response,  # noqa: S310 - fixed https URLs
        archive.open("wb") as file,
    ):
        shutil.copyfileobj(response, file, 1024 * 1024)
    with archive.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != sha256:
            archive.unlink()
            raise ValueError(f"{url} is not the expected file")
    return archive


def _tokenizer(path: Path, max_tokens: int, padding: Padding) -> CompiledTokenizer:
    """Cuts text into the numbers a model reads; every text of a batch gets the same length."""
    tokenizer = Tokenizer.from_file(path)
    tokenizer.truncation = Truncation(max_length=max_tokens)
    tokenizer.padding = padding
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
            archive = _download(EMBEDDER_URL, EMBEDDER_SHA256, folder)
            with tarfile.open(archive) as tar:
                for name in ("tokenizer.json", "model.onnx"):  # only these, by name
                    member = tar.extractfile(f"onnx/{name}")
                    if member is None:
                        raise ValueError(f"{name} is missing in the download")
                    (folder / name).write_bytes(member.read())
            archive.unlink()
        self._tokenizer = _tokenizer(folder / "tokenizer.json", 256, Padding())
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
        folder = MODELS / "bge-reranker-v2-m3"
        if not (folder / "model.onnx").exists():
            archive = _download(RERANKER_URL, RERANKER_SHA256, folder)
            with zipfile.ZipFile(archive) as files:
                for name in ("tokenizer.json", "model.onnx_data", "model.onnx"):
                    files.extract(name, folder)
            archive.unlink()
        padding = Padding(pad_id=1, pad_token="<pad>")  # noqa: S106 - from the model's config
        self._tokenizer = _tokenizer(folder / "tokenizer.json", 512, padding)
        self._session = onnxruntime.InferenceSession(str(folder / "model.onnx"))

    def scores(self, question: str, texts: Sequence[str]) -> list[float]:
        inputs = _inputs(self._tokenizer.encode_batch([(question, text) for text in texts]))
        del inputs["token_type_ids"]  # this kind of model has none
        return [float(row[0]) for row in self._session.run(None, inputs)[0]]
