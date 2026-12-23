"""The claim workflow as a fixed graph (see the plan, "The graph in code").

```
read_files ─► intake                       (scans, photos and reports; again after a question)

intake ─┬─ ask_customer ─► read_files      (at most 2 questions, then incomplete)
        ├─ incomplete (+ fraud score) ──────────────────► route_decision
        └─ coverage ┐
           fraud ───┴─► payout ─► review ─┬─ coverage_recheck ─► payout   (at most once)
                                          └─ route_decision ─┬─ specialist_review ─► decision
                                                             └─ decision ─► finalize ─► END
                     finalize ─► decision again, for a team lead, when a person's change
                                 puts the payout above 5,000 EUR
```

The order is fixed in code, so an agent cannot skip a step; models only work *inside*
steps. A graph is easier to test and to audit than agents that choose their own path.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import RetryPolicy

from claims_worker.workflow import nodes
from claims_worker.workflow.context import WorkflowContext
from claims_worker.workflow.state import ClaimState

# Model and network calls can fail for a moment; try them once more before giving up.
NETWORK_RETRY = RetryPolicy(max_attempts=2)


def build_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[ClaimState, WorkflowContext, ClaimState, ClaimState]:
    g = StateGraph(ClaimState, context_schema=WorkflowContext)

    g.add_node("read_files", nodes.read_files, retry_policy=NETWORK_RETRY)
    g.add_node("intake", nodes.intake, retry_policy=NETWORK_RETRY)
    g.add_node("ask_customer", nodes.ask_customer)
    g.add_node("incomplete", nodes.incomplete, retry_policy=NETWORK_RETRY)
    g.add_node("coverage", nodes.coverage, retry_policy=NETWORK_RETRY)
    g.add_node("fraud", nodes.fraud)
    g.add_node("payout", nodes.payout, retry_policy=NETWORK_RETRY)
    g.add_node("review", nodes.review)
    g.add_node("coverage_recheck", nodes.coverage_recheck, retry_policy=NETWORK_RETRY)
    g.add_node("route_decision", nodes.route_decision)
    g.add_node("specialist_review", nodes.specialist_review)
    g.add_node("decision", nodes.decision)
    g.add_node("finalize", nodes.finalize, retry_policy=NETWORK_RETRY)

    g.add_edge(START, "read_files")
    g.add_edge("read_files", "intake")
    g.add_conditional_edges(
        "intake", nodes.after_intake, ["ask_customer", "coverage", "fraud", "incomplete"]
    )
    g.add_edge("ask_customer", "read_files")  # the answer can come with new files
    g.add_edge(["coverage", "fraud"], "payout")  # waits for both
    g.add_edge("payout", "review")
    g.add_conditional_edges("review", nodes.after_review, ["coverage_recheck", "route_decision"])
    g.add_edge("coverage_recheck", "payout")  # fraud does not run again
    g.add_conditional_edges("route_decision", nodes.who_decides, ["specialist_review", "decision"])
    g.add_edge("specialist_review", "decision")
    g.add_edge("incomplete", "route_decision")  # a person decides with facts missing
    g.add_edge("decision", "finalize")
    # Back to a decision when a change pushed the payout above the handler's limit.
    g.add_conditional_edges("finalize", nodes.after_finalize, ["decision", END])

    return g.compile(checkpointer=checkpointer)
