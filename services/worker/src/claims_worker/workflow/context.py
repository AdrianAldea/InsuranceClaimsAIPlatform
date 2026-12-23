"""What every step may use, given to the graph at run time.

This is dependency injection for the graph: steps receive ``runtime.context`` instead of
creating models or connections themselves. Tests pass a scripted model and the in-memory
policy service; the worker passes a real model and the MCP client. In .NET terms, it is the
service provider a handler gets its dependencies from.
"""

from __future__ import annotations

from dataclasses import dataclass

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from claims_documents.storage import FileStore
from claims_worker.documents.docling import DoclingReader, ScanReader
from claims_worker.documents.guard import Guard, load_guard
from claims_worker.llm import (
    embedding_model_id,
    get_chat_model,
    get_embeddings,
    get_strong_chat_model,
    get_vision_model,
)
from claims_worker.policy_service import McpPolicyService, PolicyService
from claims_worker.retrieval.search import MAX_RESULTS
from claims_worker.rules.fraud import FraudModel
from claims_worker.settings import WorkerSettings


@dataclass(frozen=True)
class DocumentTools:
    """What the ``read_files`` step needs."""

    files: FileStore
    guard: Guard
    scans: ScanReader | None = None  # None: a scan cannot be read
    vision_model: BaseChatModel | None = None  # None: photos are not described


@dataclass(frozen=True)
class WorkflowContext:
    model: BaseChatModel
    embeddings: Embeddings
    embedding_model: str
    policy: PolicyService
    database_url: str  # psycopg form: postgresql://...
    # The review agent's model, usually the same as ``model``. None: code checks only
    # (most tests, so their scripted answers stay the same).
    review_model: BaseChatModel | None = None
    # None: the claim comes without files (most tests); ``read_files`` then does nothing.
    documents: DocumentTools | None = None
    # The trained fraud model. None: the hand-written rules (most tests, and FRAUD_SCORE=rules).
    fraud_model: FraudModel | None = None
    # For claims the first model could not settle (workflow/cascade.py). None: no cascade.
    strong_model: BaseChatModel | None = None
    query_rewrite: bool = False
    max_clauses: int = MAX_RESULTS  # how many clauses the search may give to the agent


def create_context(settings: WorkerSettings) -> WorkflowContext:
    """The real thing, for the worker and for the release gate. In .NET terms: the service
    registrations in ``Program.cs``."""
    model = get_chat_model(settings)
    return WorkflowContext(
        model=model,
        review_model=model if settings.review_agent else None,
        embeddings=get_embeddings(settings),
        embedding_model=embedding_model_id(settings),
        policy=McpPolicyService(settings.policy_service_url),
        database_url=settings.psycopg_url,
        # A missing or damaged model file stops the worker here, not in the middle of a claim.
        fraud_model=FraudModel.load() if settings.fraud_score == "model" else None,
        strong_model=get_strong_chat_model(settings),
        query_rewrite=settings.query_rewrite,
        max_clauses=settings.max_clauses,
    )


def document_tools(settings: WorkerSettings) -> DocumentTools:
    """Apart from the context, because the release gate has claims without files and does not
    need to download a classifier."""
    return DocumentTools(
        files=FileStore(settings.files_dir),
        guard=load_guard(settings),
        scans=DoclingReader(settings.docling_url, settings.docling_timeout_seconds)
        if settings.docling_url
        else None,
        vision_model=get_vision_model(settings),
    )
