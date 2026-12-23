"""The worker process: takes jobs from the job table and runs the workflow.

    uv run python -m claims_worker.runner

One loop:

1. Take the oldest queued job with ``FOR UPDATE SKIP LOCKED``: two workers never take the
   same job, and a job left "running" by a crashed worker is taken again after 10 minutes.
2. Load the claim's saved graph state (the thread id is the claim id) and decide what to
   run: a new claim starts, a paused claim resumes with the person's answer, and a claim
   that stopped half-way because of a crash continues from its last finished step.
3. After every finished step: one audit row and the step's model calls, for live updates.
4. When the graph pauses: the claim status says who it waits for, and before a decision
   a new recommendation version is saved.

In .NET terms this is a ``BackgroundService`` reading from a queue, with the LangGraph
checkpointer playing the part of a durable orchestration (like Durable Functions).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

import psycopg
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from claims_worker.llm import embedding_model_id, get_chat_model, get_embeddings
from claims_worker.policy_service import McpPolicyService
from claims_worker.settings import get_settings
from claims_worker.tracing import ModelCall, ModelCallRecorder, langfuse_handler
from claims_worker.workflow.context import WorkflowContext
from claims_worker.workflow.graph import build_graph
from claims_worker.workflow.state import ClaimState

log = logging.getLogger("claims_worker.runner")
MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 30
WAITING_STATUS = {
    "question": "waiting_for_customer",
    "fraud_review": "with_specialist",
    "approval": "ready_for_decision",
}


@dataclass(frozen=True)
class Job:
    id: int
    claim_id: str
    kind: str
    payload: dict[str, Any]
    attempts: int


def take_job(conn: psycopg.Connection[Any]) -> Job | None:
    """Lock and return the next job, or None. Jobs of one claim run one at a time."""
    row = conn.execute(
        """
        UPDATE claim_job SET status = 'running', locked_at = now(), attempts = attempts + 1
        WHERE id = (
            SELECT j.id FROM claim_job j
            WHERE ((j.status = 'queued' AND j.run_after <= now())
                   OR (j.status = 'running' AND j.locked_at < now() - interval '10 minutes'))
              AND NOT EXISTS (
                  SELECT 1 FROM claim_job r
                  WHERE r.claim_id = j.claim_id AND r.id < j.id
                    AND r.status IN ('queued', 'running'))
            ORDER BY j.id
            FOR UPDATE SKIP LOCKED
            LIMIT 1)
        RETURNING id, claim_id, kind, payload, attempts
        """
    ).fetchone()
    conn.commit()
    if row is None:
        return None
    return Job(row[0], str(row[1]), row[2], row[3], row[4])


def requeue_interrupted_jobs(conn: psycopg.Connection[Any]) -> None:
    """At start-up: jobs left 'running' by a stopped worker are queued again at once,
    instead of after the 10-minute lease. Compose runs one worker; with several, each
    would need a heartbeat so one worker's start does not take another's running job."""
    count = conn.execute(
        "UPDATE claim_job SET status = 'queued', run_after = now(), attempts = attempts - 1"
        " WHERE status = 'running'"
    ).rowcount
    conn.commit()
    if count:
        log.info("queued %s job(s) again that a stopped worker left running", count)


def initial_state(conn: psycopg.Connection[Any], claim_id: str) -> ClaimState:
    claim = conn.execute(
        """
        SELECT number, policy_number, incident_date, description, amount_claimed,
               documents, created_at::date
        FROM claim WHERE id = %s
        """,
        (claim_id,),
    ).fetchone()
    if claim is None:
        raise LookupError(f"claim {claim_id} not found")
    lines = conn.execute(
        "SELECT line_id, description, net, vat, betterment FROM estimate_line "
        "WHERE claim_id = %s ORDER BY id",
        (claim_id,),
    ).fetchall()
    return {
        "claim_id": claim_id,
        "reference": f"CLM-{claim[0]}",
        "policy_number": claim[1],
        "incident_date": claim[2].isoformat(),
        "description": claim[3],
        "amount_claimed": str(claim[4]),
        "documents": list(claim[5]),
        "reported_on": claim[6].isoformat(),
        "estimate": [
            {
                "id": line[0],
                "description": line[1],
                "net": str(line[2]),
                "vat": str(line[3]),
                "betterment": str(line[4]),
            }
            for line in lines
        ],
    }


def customer_of(conn: psycopg.Connection[Any], claim_id: str) -> str:
    """Who submitted the claim. Read from its row for every job, not from the saved state, so
    a claim from before this column existed can go on too."""
    row = conn.execute("SELECT customer_id FROM claim WHERE id = %s", (claim_id,)).fetchone()
    return str(row[0] or "") if row else ""


def audit(
    conn: psycopg.Connection[Any], claim_id: str, action: str, detail: dict[str, Any]
) -> None:
    """One row in the permanent log. ``detail`` holds IDs, versions and fixed codes only: the
    database refuses any other key (migration 0007), because rows can never be deleted."""
    conn.execute(
        "INSERT INTO audit_event (claim_id, actor, action, detail) VALUES (%s, 'worker', %s, %s)",
        (claim_id, action, Jsonb(detail)),
    )


def step_detail(step: str, update: dict[str, Any]) -> dict[str, Any]:
    """What the permanent log keeps of a finished step. The step's full result can hold the
    customer's words and the letter; it stays in the saved workflow state, and the parts a
    person needs are in ``recommendation`` and ``claim``."""
    detail = {
        "missing": update.get("missing"),  # document kinds, such as "police_report"
        "wording_version": update.get("policy", {}).get("wordingVersion"),
        "prompt_version": update.get("prompt_versions", {}).get(step)
        or update.get("coverage", {}).get("prompt_version"),
        "status": update.get("outcome", {}).get("status"),
    }
    return {key: value for key, value in detail.items() if value}


def pause_detail(interrupt: Any) -> dict[str, Any]:
    """The pause's id, which lets the API tie the person's answer to this exact pause, and
    what it waits for. The API reads both from this row."""
    pause = interrupt.value
    asked = {key: pause[key] for key in ("missing", "role") if key in pause}
    return {"interrupt_id": interrupt.id, **asked}


def set_status(conn: psycopg.Connection[Any], claim_id: str, status: str) -> None:
    conn.execute(
        "UPDATE claim SET status = %s, updated_at = now() WHERE id = %s", (status, claim_id)
    )


def save_recommendation(conn: psycopg.Connection[Any], claim_id: str, state: ClaimState) -> int:
    review: dict[str, Any] = state.get("review", {"problems": []})
    version: int = conn.execute(
        "SELECT coalesce(max(version), 0) + 1 FROM recommendation WHERE claim_id = %s",
        (claim_id,),
    ).fetchone()[0]  # type: ignore[index]
    conn.execute(
        """
        INSERT INTO recommendation
            (claim_id, version, coverage, fraud, payout, problems, decided_by_role)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            claim_id,
            version,
            # The wording version goes with the coverage, so the screen can show the clauses.
            Jsonb(
                {
                    **state.get("coverage", {}),
                    "wording_version": state.get("policy", {}).get("wordingVersion"),
                    # "active", "cancelled", ...: a person may only correct the outcome
                    # (change) when the policy was in force.
                    "policy_status": state.get("policy", {}).get("status"),
                }
            ),
            # The specialist's finding goes with the fraud score, for the person deciding.
            Jsonb({**state.get("fraud", {}), "specialist": state.get("specialist")}),
            Jsonb(state.get("payout")) if state.get("payout") else None,
            Jsonb(review["problems"]),
            state.get("decided_by_role", "handler"),
        ),
    )
    return version


def save_model_calls(conn: psycopg.Connection[Any], claim_id: str, calls: list[ModelCall]) -> None:
    """One agent_run row per model call (see tracing.py)."""
    for call in calls:
        conn.execute(
            "INSERT INTO agent_run (claim_id, step, model, input_tokens, output_tokens,"
            " duration_ms, ok, error) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                claim_id,
                call.step,
                call.model,
                call.input_tokens,
                call.output_tokens,
                call.duration_ms,
                call.ok,
                call.error,
            ),
        )


def run_job(
    job: Job,
    graph: Any,
    context: WorkflowContext,
    conn: psycopg.Connection[Any],
    recorder: ModelCallRecorder,
    tracers: Sequence[BaseCallbackHandler] = (),
) -> str:
    """Run the graph for one job until it pauses or ends, then record the result.

    Returns the new claim status. The result (pause row, recommendation, letter, status) is
    written but NOT committed: ``work_once`` commits it together with "job done", so either
    both are saved or neither, and a retried job never runs the graph a second time.
    """
    configurable = {"thread_id": job.claim_id}
    config: dict[str, Any] = {
        "configurable": configurable,
        # Model-call recorders (agent_run, Langfuse). LangGraph hands them to every step.
        "callbacks": [recorder, *tracers],
        "metadata": {"claim_id": job.claim_id},
    }
    # Every question to the policy service is about this claim's customer and nobody else.
    context = replace(context, policy=context.policy.for_customer(customer_of(conn, job.claim_id)))
    snapshot = graph.get_state({"configurable": configurable})

    graph_input: Any = None
    run = True
    if not snapshot.values:
        graph_input = initial_state(conn, job.claim_id)  # a new claim
    elif snapshot.interrupts:
        waiting = snapshot.interrupts[0]
        # A person's answer belongs to one pause: the API copies that pause's id into the
        # job. If the claim now waits at another pause (even a second question of the same
        # kind), this answer was already used and the job is a retry: don't use it twice.
        expected = job.payload.get("interrupt_id") or waiting.id
        if job.kind == "resume" and expected == waiting.id:
            graph_input = Command(resume=job.payload)
        else:
            run = False
    elif snapshot.next:
        graph_input = None  # stopped half-way (crash): continue from the last finished step
    else:
        run = False  # already finished

    if run:
        set_status(conn, job.claim_id, "in_progress")
        conn.commit()
        for chunk in graph.stream(graph_input, config, context=context, stream_mode="updates"):
            if chunk.get("__metadata__", {}).get("cached"):
                # A step that finished before a crash is replayed from the saved state, not
                # run again; it already has its audit row.
                continue
            for step, update in chunk.items():
                if step.startswith("__"):  # __interrupt__: a pause, not a finished step
                    continue
                # One row per finished step, committed at once, so the live status moves.
                audit(conn, job.claim_id, step, step_detail(step, update or {}))
                # Its model calls too: a stopped worker never reaches the end of the job, and
                # a finished step does not run again, so its calls would be lost.
                save_model_calls(conn, job.claim_id, recorder.take())
                conn.commit()
        snapshot = graph.get_state({"configurable": configurable})
    return record_result(conn, job.claim_id, snapshot)


def record_result(conn: psycopg.Connection[Any], claim_id: str, snapshot: Any) -> str:
    """Write what the graph's state means for the claim. Not committed here (see run_job)."""
    status = _status_for(snapshot)
    if snapshot.interrupts:
        # Record the pause now, so the history shows the question before the answer.
        # (The pausing step itself gets its row when it finishes, after the resume.)
        pause = snapshot.interrupts[0].value
        audit(conn, claim_id, f"waiting_{pause['type']}", pause_detail(snapshot.interrupts[0]))
        if pause["type"] in ("approval", "fraud_review"):
            # The fraud specialist and the person deciding both read the recommendation.
            version = save_recommendation(conn, claim_id, snapshot.values)
            audit(conn, claim_id, "recommendation", {"recommendation_version": version})
    if not snapshot.next:
        outcome = snapshot.values.get("outcome", {})
        conn.execute(
            "UPDATE claim SET amount_approved = %s, decision_letter = %s WHERE id = %s",
            (outcome.get("amount"), outcome.get("letter"), claim_id),
        )
        audit(conn, claim_id, "finished", {"status": status})
    set_status(conn, claim_id, status)
    return status


def _status_for(snapshot: Any) -> str:
    if snapshot.interrupts:
        return WAITING_STATUS[snapshot.interrupts[0].value["type"]]
    if snapshot.next:
        return "in_progress"
    return str(snapshot.values.get("outcome", {}).get("status", "closed"))


def finish_job(conn: psycopg.Connection[Any], job: Job, error: Exception | None) -> None:
    if error is None:
        conn.execute("UPDATE claim_job SET status = 'done' WHERE id = %s", (job.id,))
    elif job.attempts < MAX_ATTEMPTS:
        # Wait 30 s, then 60 s: a model that is starting (or Ollama loading) gets time.
        conn.execute(
            "UPDATE claim_job SET status = 'queued', last_error = %s,"
            " run_after = now() + make_interval(secs => %s) WHERE id = %s",
            (repr(error), RETRY_DELAY_SECONDS * job.attempts, job.id),
        )
    else:
        # Give up. A handler or team lead can press "Run again" (status "Needs attention").
        conn.execute(
            "UPDATE claim_job SET status = 'failed', last_error = %s WHERE id = %s",
            (repr(error), job.id),
        )
        set_status(conn, job.claim_id, "needs_attention")
        # Only the kind of error: its message can quote the claim. The message is in the job.
        detail = {"job_id": job.id, "error_type": type(error).__name__}
        audit(conn, job.claim_id, "needs_attention", detail)
    conn.commit()


def work_once(
    graph: Any,
    context: WorkflowContext,
    conn: psycopg.Connection[Any],
    tracers: Sequence[BaseCallbackHandler] = (),
) -> bool:
    """Run one job if there is one. Returns False when the queue was empty."""
    job = take_job(conn)
    if job is None:
        return False
    log.info("job %s: %s claim %s", job.id, job.kind, job.claim_id)
    recorder = ModelCallRecorder()
    try:
        status = run_job(job, graph, context, conn, recorder, tracers)
        log.info("job %s: claim %s is %s", job.id, job.claim_id, status)
        save_model_calls(conn, job.claim_id, recorder.take())
        finish_job(conn, job, None)
    except Exception as error:
        conn.rollback()
        log.exception("job %s failed", job.id)
        save_model_calls(conn, job.claim_id, recorder.take())  # the failed step's calls
        finish_job(conn, job, error)
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    model = get_chat_model(settings)
    context = WorkflowContext(
        model=model,
        review_model=model if settings.review_agent else None,
        embeddings=get_embeddings(settings),
        embedding_model=embedding_model_id(settings),
        policy=McpPolicyService(settings.policy_service_url),
        database_url=settings.psycopg_url,
    )
    # The checkpointer needs its own connection in autocommit mode (LangGraph's rule).
    with (
        psycopg.connect(
            settings.psycopg_url, autocommit=True, prepare_threshold=0, row_factory=dict_row
        ) as saver_conn,
        psycopg.connect(settings.psycopg_url) as conn,
    ):
        saver = PostgresSaver(saver_conn)
        saver.setup()  # creates or updates LangGraph's own tables
        requeue_interrupted_jobs(conn)
        graph = build_graph(saver)
        tracer = langfuse_handler(settings)
        tracers = [tracer] if tracer else []
        log.info("worker started, model %s", settings.llm_provider)
        while True:
            if not work_once(graph, context, conn, tracers):
                time.sleep(1)


if __name__ == "__main__":
    main()
