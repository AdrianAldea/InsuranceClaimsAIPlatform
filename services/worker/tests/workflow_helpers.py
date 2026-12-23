"""Shared pieces for the workflow tests: scripted model answers, claims, and two ways to run
the workflow. ``Run`` drives the graph alone, in memory; ``worker_process`` runs the real
worker code on the test database, next to the API."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from typing import Any

import psycopg
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row

from claims_worker.agents.fake import ScriptedChatModel
from claims_worker.agents.photos import PARTS
from claims_worker.llm import HashingEmbeddings
from claims_worker.policy_service import InMemoryPolicyService
from claims_worker.runner import work_once
from claims_worker.workflow.context import DocumentTools, WorkflowContext
from claims_worker.workflow.graph import build_graph
from claims_worker.workflow.state import ClaimState

# --- claims and model answers -------------------------------------------------------------

ANA_LINES = [
    {"id": "L1", "description": "Replace rear bumper", "net": "661.16", "vat": "138.84"},
    {"id": "L2", "description": "Paint rear bumper", "net": "495.87", "vat": "104.13"},
    {"id": "L3", "description": "Labour for bumper replacement", "net": "165.29", "vat": "34.71"},
    {"id": "L4", "description": "Polish front left door", "net": "198.35", "vat": "41.65"},
]


def lines(raw: list[dict[str, str]]) -> list[Any]:
    return [{**line, "betterment": "0"} for line in raw]


def claim(**changes: Any) -> ClaimState:
    state: dict[str, Any] = {
        "claim_id": "00000000-0000-0000-0000-000000000001",
        "reference": "CLM-1001",
        "policy_number": "POL-2026-0042",
        "incident_date": "2026-11-14",
        "reported_on": "2026-11-15",
        "description": "Someone hit my parked car overnight and drove off.",
        "amount_claimed": "1840.00",
        "documents": ["police_report", "repair_estimate"],
        "estimate": lines(ANA_LINES),
    }
    state.update(changes)
    return state  # type: ignore[return-value]


def intake_answer(kind: str = "parked_damage", known: bool | None = False) -> dict[str, Any]:
    return {
        "incident_type": kind,
        "other_driver_known": known,
        "place": "street",
        "country": None,
        "damaged_parts": ["rear bumper"],
        "summary": "Parked car hit by an unknown driver.",
    }


COVERED = {
    "answer": "covered",
    "cover_type": "parked",
    "removed_items": [{"line_id": "L4", "clause_id": "6.1", "reason": "Door not damaged"}],
    "citations": [
        {"clause_id": "4.2", "quote": "caused by another vehicle while your car is parked"},
        {"clause_id": "6.1", "quote": "cosmetic work, such as polishing, on panels"},
    ],
    "missing_information": [],
    "explanation": "Covered under 4.2. Polishing an undamaged door is excluded by 6.1.",
}
INVENTED = {
    **COVERED,
    "citations": [{"clause_id": "4.2", "quote": "we pay for absolutely all damage"}],
}
COVERED_NO_REMOVALS = {
    **COVERED,
    "removed_items": [],
    "citations": [COVERED["citations"][0]],
}


def review_answer(**changes: Any) -> dict[str, Any]:
    """What the review agent answers when it finds nothing wrong with ``COVERED``."""
    return {
        "statements": [],
        "conclusion": "Covered under 4.2.",
        "explanation_says": "covered",
        "clause_check": "Somebody hit a parked car.",
        "clause": "4.2",
        "lines": [
            {"line_id": "L4", "why": "Polishing a door that is not damaged", "excluded": True}
        ],
        **changes,
    }


def photo_answers(
    description: str = "", second_look: str = "broken", shows_car: bool = True, **states: str
) -> list[dict[str, Any]]:
    """What the vision model answers about one photo, question by question:
    ``photo_answers(rear_bumper="damaged")``."""
    parts = dict.fromkeys(PARTS, "whole") | states
    named = [state for state in parts.values() if state in ("damaged", "missing")]
    return [
        {"text": ""},
        {"shows_car": shows_car, "description": description, "parts": parts},
        *({"shape": "As scripted", "damage": second_look} for _ in named),
    ]


# Two lines: the agents remove L2 under 6.1, which keeps the payout under 5,000 EUR.
BIG_LINES = [
    {
        "id": "L1",
        "description": "Replace rear bumper and boot lid",
        "net": "3000.00",
        "vat": "630.00",
    },
    {"id": "L2", "description": "Polish front left door", "net": "1500.00", "vat": "315.00"},
]
COVERED_TWO_LINES = {
    **COVERED,
    "removed_items": [{"line_id": "L2", "clause_id": "6.1", "reason": "Door not damaged"}],
}


# --- the graph alone, in memory -----------------------------------------------------------


def context(answers: list[Any], database_url: str) -> tuple[WorkflowContext, ScriptedChatModel]:
    model = ScriptedChatModel(answers=answers)
    embedder = HashingEmbeddings()
    ctx = WorkflowContext(
        model=model,
        embeddings=embedder,
        embedding_model=embedder.model_id,
        policy=InMemoryPolicyService(today=date(2026, 12, 21)),
        database_url=database_url,
    )
    return ctx, model


class Run:
    """Drives one claim through the graph, like the worker does, and records the steps."""

    def __init__(self, answers: list[Any], database_url: str) -> None:
        self.graph = build_graph(InMemorySaver())
        self.ctx, self.model = context(answers, database_url)
        self.config: Any = {"configurable": {"thread_id": "t1"}}
        self.steps: list[str] = []

    def go(self, graph_input: Any) -> dict[str, Any] | None:
        """Run until the next pause; return what the pause asks for, or None at the end."""
        for chunk in self.graph.stream(
            graph_input, self.config, context=self.ctx, stream_mode="updates"
        ):
            self.steps += [step for step in chunk if step != "__interrupt__"]
        snapshot = self.graph.get_state(self.config)
        return snapshot.interrupts[0].value if snapshot.interrupts else None

    @property
    def state(self) -> dict[str, Any]:
        return dict(self.graph.get_state(self.config).values)


def reviewed_run(answers: list[Any], reviews: list[Any], database_url: str) -> Run:
    run = Run(answers, database_url)
    run.ctx = replace(run.ctx, review_model=ScriptedChatModel(answers=reviews))
    return run


def problems(run: Run) -> list[dict[str, str]]:
    result: list[dict[str, str]] = run.state["review"]["problems"]
    return result


# --- the API and the worker, on the test database -----------------------------------------

STAFF = {"Authorization": "Bearer dev-adrian"}  # claims handler


@contextmanager
def worker_process(
    url: str, answers: list[Any], documents: DocumentTools | None = None
) -> Iterator[Any]:
    """A fresh worker: new connections, new checkpointer, new graph. ``documents=None``: this
    worker does not look at the uploaded files."""
    ctx, _ = context(answers, url)
    ctx = replace(ctx, documents=documents)
    with (
        psycopg.connect(url, autocommit=True, prepare_threshold=0, row_factory=dict_row) as sc,
        psycopg.connect(url) as conn,
    ):
        saver = PostgresSaver(sc)
        saver.setup()
        graph = build_graph(saver)
        yield lambda: work_once(graph, ctx, conn)


def new_claim(api: TestClient) -> str:
    estimate = [
        {"line_id": line["id"], "description": line["description"], "net": line["net"],
         "vat": line["vat"]}
        for line in ANA_LINES
    ]  # fmt: skip
    response = api.post(
        "/claims",
        json={
            "policy_number": "POL-2026-0042",
            "incident_date": "2026-11-14",
            "description": "My parked car was hit overnight and the driver drove off.",
            "amount_claimed": "1840.00",
            "documents": ["repair_estimate"],
            "estimate": estimate,
        },
    )
    assert response.status_code == 201, response.text
    claim_id: str = response.json()["id"]
    assert api.post(f"/claims/{claim_id}/submit").status_code == 202
    return claim_id


def status(api: TestClient, claim_id: str) -> str:
    result: str = api.get(f"/claims/{claim_id}", headers=STAFF).json()["status"]
    return result
