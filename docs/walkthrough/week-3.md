# Week 3 walkthrough: the claim workflow

> **This page describes week 3 as it was built.** Later weeks changed some of it; "Since
> then" at the end lists what. For the platform as it runs today, read
> [architecture.md](../architecture.md).

Week 3 goal from the plan: *a text claim goes from report to decision, even if the worker
restarts in between, with one audit row per step.* The test that proves it is
`services/worker/tests/test_runner.py::test_claim_survives_worker_restarts`.

```mermaid
flowchart TD
    START([submit]) --> intake
    intake -->|documents missing, < 2 questions| ask[ask_customer ⏸]
    ask --> intake
    intake -->|still missing after 2| incomplete
    intake -->|complete| coverage & fraud
    coverage --> payout
    fraud --> payout
    payout --> review
    review -->|coverage problem, first time| recheck[coverage_recheck]
    recheck --> payout
    review --> route[route_decision]
    route -->|fraud score ≥ 0.5| specialist[specialist_review ⏸]
    route --> decision[decision ⏸]
    specialist --> decision
    incomplete --> route
    decision --> finalize --> END([approved / rejected + letter])
    finalize -->|a change puts it above 5,000 EUR| decision
```

⏸ marks a pause: the claim waits for a person, for days if needed, and no process waits
with it.

---

## Step 1. New tables (`services/api/migrations/versions/0003_workflow_tables.py`)

| Table | Why |
| --- | --- |
| `estimate_line` | The repair estimate, one row per line, exact amounts. Removals point to `line_id`. |
| `claim_job` | The job table: the queue between the API and the worker. |
| `recommendation` | What the agents propose, with a version number. |
| `decision` | What a person decided, on which recommendation version. |
| `audit_event` | Permanent history. A trigger refuses `UPDATE`, `DELETE` and `TRUNCATE`. |

**The audit log is append-only in the database, not only in the code.** A bug, a script
or a person with SQL access cannot rewrite history; they get
`audit_event rows cannot be changed or deleted`. It has no foreign key to `claim` on
purpose: claim files are deleted after 90 days, the history is kept with IDs only. (That is the
plan. IDs only is built since then, see
[what the history keeps](../architecture.md#what-the-permanent-history-keeps); deleting after
90 days is not.)

LangGraph creates its own tables (`checkpoints`, `checkpoint_writes`, ...). Alembic is
told to ignore them in `migrations/env.py`, otherwise `alembic check` would want to drop
them.

**Review:** try `UPDATE audit_event SET actor = 'me'` in psql and read the error.

---

## Step 2. The graph (`services/worker/src/claims_worker/workflow/graph.py`)

The graph is the plan's "graph in code", now running. Things to notice:

* **The order is fixed in code.** Models only work *inside* steps; they cannot skip one.
* **Coverage and fraud run side by side.** `g.add_edge(["coverage", "fraud"], "payout")`
  makes payout wait for both, like `Task.WhenAll` in C#.
* **Every loop has a limit.** Two customer questions (`MAX_QUESTIONS`), one coverage
  recheck (`MAX_RECHECKS`), two tries per model call inside the coverage agent.
* **Recheck is its own step**, so payout does not wait for a second fraud result.
* **Retries for network steps** (`RetryPolicy(max_attempts=2)`) on every step that calls the
  model or the policy service and cannot go on without it. Wrong data is not retried; only
  failures like a dropped connection are.

The **state** (`workflow/state.py`) is a `TypedDict`: a dictionary with known keys, like a
C# record where every property is optional. Each step returns only what it changed and
LangGraph merges it in. Money stays a string (`"1400.00"`) in the state, because the state
is saved as JSON.

**Dependencies** (`workflow/context.py`) reach the steps as `runtime.context`: the model,
the embeddings, the policy service and the database URL. Tests pass a scripted model and
an in-memory policy service; the worker passes a real model and the MCP client.

---

## Step 3. The steps (`workflow/nodes.py`)

| Step | Who works | What it does |
| --- | --- | --- |
| `intake` | model + code | The intake agent reads the customer's text into facts. Code decides what is missing, from a checklist per wording version (`agents/intake.py`). |
| `ask_customer` | person ⏸ | Asks for the missing items. Answers can add documents or a new estimate. |
| `incomplete` | code | After two questions: only the fraud score, then a person decides with facts missing. |
| `coverage` | model + code | Week 2's search and coverage agent. A cancelled policy needs no model. |
| `fraud` | code | Rules with reasons (`rules/fraud.py`). If it fails, the claim continues with "no score". |
| `payout` | code | Week 1's `calculate_payout`, only for a covered answer that passed the checks. |
| `review` | code (and a model since week 4) | Quote check result, sum check, payout ≤ amount claimed, open points. Each problem names its source. |
| `coverage_recheck` | model + code | Coverage again, with the review's problems as feedback. Once. |
| `route_decision` | code | Team lead above 5,000 EUR, otherwise a handler. |
| `specialist_review` | person ⏸ | Fraud score 0.5 or more: a specialist looks first. Their finding informs; it never rejects. |
| `decision` | person ⏸ | Approve, change (choose lines not paid) or reject. |
| `finalize` | code | Recalculates the amount from the lines the person kept, and fills in the letter template. |

**The rule that prevents the most common LangGraph bug:** when a paused claim resumes, the
paused step starts again *from its first line*; `interrupt()` then returns the person's
answer instead of pausing. So a pausing step must do nothing before `interrupt()` that
must not happen twice. Our pausing steps only pause; the audit log and status are written
by the runner, after a step has finished.

---

## Step 4. The worker (`services/worker/src/claims_worker/runner.py`)

```powershell
uv run python -m claims_worker.runner
```

The worker is a loop around the job table, like a .NET `BackgroundService` reading a
queue:

1. **Take a job** with `UPDATE ... WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1)`.
   `SKIP LOCKED` lets several workers share one table without taking the same job. Jobs
   of one claim run in order. A job left "running" by a crashed worker is taken again
   after 10 minutes.
2. **Decide what to run** from the saved graph state (thread id = claim id):
   no state yet: start; paused: resume with the person's answer (`Command(resume=...)`);
   stopped half-way by a crash: continue from the last finished step (`None` as input).
3. **Stream the steps.** After each finished step: one audit row and the claim status,
   committed at once, so live updates move. Steps that finished before a crash are
   replayed from the saved state, marked `cached`, and get no second audit row.
4. **On a pause:** an audit row `waiting_question`, `waiting_fraud_review` or
   `waiting_approval` records what the claim waits for, the claim status says it too, and
   before a decision a new recommendation version is saved. The pausing step gets its own
   row later, when it finishes after the resume.
5. **On an error:** the job goes back to the queue, up to 3 attempts with a wait of 30 s and
   then 60 s, then the claim is `needs_attention` until a handler or team lead presses *Run
   again*.

The **checkpointer** (`PostgresSaver`) saves the state after every step. That is what lets
a claim wait for days and survive restarts: like Azure Durable Functions, the state lives
in a database, not in a process.

**Review:** `test_runner.py`. Each `worker_process(...)` opens new connections and builds
a new graph, like a restarted process. The crash test makes the model fail twice in the
coverage step, then checks that the next worker does not run intake or fraud again.

---

## Step 5. The API (`services/api/src/claims_api/routes/`)

Creating and reading claims is in `claims.py`, what people send to the workflow in
`workflow.py`, live updates in `events.py`; `claim_service.py` has what they share.

| Request | Allowed when the claim is | Does |
| --- | --- | --- |
| `POST /claims` | | Draft claim, now with `documents` and `estimate` lines |
| `POST /claims/{id}/submit` | draft | Queues the start job |
| `POST /claims/{id}/answers` | waiting for customer | Saves documents or a new estimate, queues a resume |
| `POST /claims/{id}/specialist` | with specialist | Queues a resume with the finding |
| `POST /claims/{id}/decision` | ready for decision | Checks the version (409), the role (403), the reasons (422); queues a resume |
| `GET /claims/{id}/recommendation` | | Latest recommendation |
| `GET /claims/{id}/audit` | | Full history |
| `GET /claims/{id}/events` | | Live updates (Server-Sent Events) |

Every write endpoint does three things in **one transaction**: the change, the job and an
audit row. Either all three happen or none. It locks the claim row (`SELECT ... FOR
UPDATE`), so two clicks on "Submit" cannot both pass the status check. It answers
`202 Accepted` at once; the worker does the slow part.

**Optimistic concurrency on decisions:** the handler sends the recommendation version they
looked at. If the agents produced a newer one meanwhile, the API answers `409 Conflict`.
Same idea as a `rowversion` / `[ConcurrencyCheck]` in EF Core.

**Customers never see internal statuses** (`customer_status` in `schemas.py`): a claim
with a fraud specialist shows "Being assessed", like any other.

**Live updates** use FastAPI's built-in Server-Sent Events: the browser opens
`new EventSource("/claims/{id}/events")` and receives a `step` event per finished step and
a `status` event per change. SSE is one-way HTTP, simpler than SignalR or WebSockets when
only the server talks. This version checks the database once a second; PostgreSQL
`LISTEN/NOTIFY` can replace that later without changing what the browser receives.

---

## Step 6. Running it

With Ollama running on your PC, `docker compose up --build` starts the worker too, and you can
walk Ana's claim through every pause with PowerShell:
[LAUNCH.md, section 6](../../LAUNCH.md#6-the-same-claim-from-powershell).

---

## What week 3 does not do yet

Week 4 built the first four of these. The last two are still open.

* **PDF estimates.** Lines are typed in through the API. Reading digital PDFs moves to
  week 4, with file upload.
* **Sign-in.** The decision body says who decides and in which role; week 4 adds test
  users so the API knows it instead of trusting the body.
* **`agent_run` table** with tokens and cost per model call: week 4, with Langfuse.
* **A review agent.** Review is code checks only. The plan's review agent comes later.
* **Deadlines** (reminder after 7 days, and so on): a scheduled job, later.
* **The 2026 glass excess and the theft-of-parts limit** in the payout code: open in week 3,
  built on 23 December (`rules/cover_types.py`).
* **A trained fraud model** in place of the rules, with its own threshold (0.15, not 0.5): built on
  23 December, see [Phase 4](phase-4.md).

## Since then

* The first step is now `read_files`, which reads scans, photos and reports ([Phase 3](phase-3.md)).
* A job that was cut off because the worker stopped used up one of its three attempts. Before 23 December
  it did not count, so a claim that made the worker stop was tried again for ever.
* A claim counts as reported on the day it was submitted, not on the day its draft was made.
* An incomplete claim that was also reported late says both to the person who decides.

## Your tasks this week

1. Review the pull request, starting with this page and `test_runner.py`.
2. Try to break it: answer a question twice, decide on an old version, decide as a handler
   on a team-lead claim, stop the worker in the middle (`docker compose stop worker`).
3. ~~Keep filling in the test claims C06 to C20.~~ See week 2.
