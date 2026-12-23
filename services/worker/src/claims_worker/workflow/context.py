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

from claims_worker.policy_service import PolicyService
from claims_worker.rules.fraud import FraudModel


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
    # The trained fraud model. None: the hand-written rules (most tests, and FRAUD_SCORE=rules).
    fraud_model: FraudModel | None = None
