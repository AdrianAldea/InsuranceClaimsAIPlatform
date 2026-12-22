"""What every step may use, given to the graph at run time.

This is dependency injection for the graph: steps receive ``runtime.context`` instead of
creating models or connections themselves. Tests pass a scripted model and the in-memory
policy service; production passes Azure OpenAI and the MCP client. In .NET terms, it is
the service provider a handler gets its dependencies from.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from claims_worker.policy_service import PolicyService


@dataclass(frozen=True)
class WorkflowContext:
    model: BaseChatModel
    embeddings: Embeddings
    embedding_model: str
    policy: PolicyService
    database_url: str  # psycopg form: postgresql://...
    today: date
    # The review agent's model, usually the same as ``model``. None: code checks only
    # (most tests, so their scripted answers stay the same).
    review_model: BaseChatModel | None = None
