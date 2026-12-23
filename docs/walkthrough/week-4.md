# Week 4 walkthrough: the first release

> **This page describes week 4 as it was built.** Later weeks changed some of it; "Since
> then" at the end lists what. For the platform as it runs today, read
> [architecture.md](../architecture.md).

Week 4 goal from the plan: *a person can use it end to end, on a screen, with sign-in, PDF
documents, a second opinion from a model, and a record of every model call.* Everything runs
on your PC with Docker and Ollama; the project does not need Azure.

| Part | Where | Proved by |
| --- | --- | --- |
| Decision letter and approved amount on the claim | `runner.py`, migration `0004` | `test_runner.py::test_claim_survives_worker_restarts` |
| Claims screen (React) | `web/` | `DecisionPanel.test.tsx`, a browser click-through |
| Test-user sign-in | `claims_api/auth.py` | `test_workflow_api.py::test_who_may_do_what` |
| PDF upload | `claims_api/documents.py`, `routes/files.py` | `test_pdf_estimate_replaces_the_lines`, `test_bad_files_are_refused_with_a_reason` |
| Review agent | `agents/review.py`, `prompts/review.md`, `workflow/nodes.py` | `test_review.py` |
| Model-call records, Langfuse | `tracing.py`, migration `0005` | `test_runner.py` (agent-runs asserts) |
| Release gate | `.github/workflows/ci.yml` (`release-gate` job) | CI |

```mermaid
sequenceDiagram
    actor Ana as Ana (customer)
    participant Web as React screen
    participant API as Claims API
    participant DB as PostgreSQL
    participant W as Worker (LangGraph)
    actor Adrian as Adrian (handler)

    Ana->>Web: Report a claim + estimate PDF
    Web->>API: POST /claims (Bearer dev-ana)
    Web->>API: POST /claims/{id}/files (multipart)
    API->>API: pypdf reads lines, checks the total
    API->>DB: claim_file + estimate_line
    Web->>API: POST /claims/{id}/submit
    API->>DB: job + audit row
    W->>DB: take job
    W->>W: intake, coverage + fraud, payout, review (code, then model)
    W->>DB: audit rows, agent_run rows, recommendation
    Adrian->>Web: open claim, open quoted clauses
    Web->>API: POST /decision (Bearer dev-adrian)
    W->>DB: letter + approved amount
    Web-->>Ana: "We will pay 1400.00 EUR"
```

---

## Step 1. The decision on the claim (migration `0004`)

When the graph ends, the runner copies the outcome to `claim.amount_approved` and
`claim.decision_letter`. The screen reads the claim; it does not have to dig in the
LangGraph state. The letter is written by code (`workflow/letters.py`), not by a model:
a letter about money must say exactly what was decided.

**Review:** in `runner.py`, find the `UPDATE claim SET amount_approved` line and check it
only runs when `snapshot.next` is empty (the graph has finished).

---

## Step 2. The claims screen (`web/`)

React 19 + TypeScript + Vite. In Docker it is built once and served by nginx, which also
forwards `/api` to FastAPI (`web/nginx.conf`, with `proxy_buffering off` so live updates are
not held back). No Node.js is needed on your PC.

| .NET idea | Here |
| --- | --- |
| Razor component | A function that returns JSX (`components/*.tsx`) |
| Typed `HttpClient` | `api.ts` |
| SignalR | Server-Sent Events: `hooks.ts` (`EventSource`) and `GET /claims/{id}/events` |
| xUnit + bUnit | vitest + Testing Library (`*.test.tsx`) |

Rules from the plan that the screen enforces:

* **Approve stays disabled until every quoted clause has been opened.** The handler must
  read the clause, not only the model's summary (`DecisionPanel.tsx`).
* **Reject or change needs a reason code and a reason.** Both are kept with the decision; the
  audit log gets only the code.
* **Money is never calculated in the browser** except the cents sum in the new-claim form,
  which is only shown; the API and `rules/payout.py` decide the amounts.
* **Customers never see internal steps**: no scores, no recommendation, no history.

---

## Step 3. Test-user sign-in (`claims_api/auth.py`)

Real sign-in (Keycloak) comes in Phase 5. Until then, test users with fixed
tokens: `Authorization: Bearer dev-ana`. The point is that **the API checks the role**,
not the screen. A screen can be bypassed with PowerShell; the API cannot.

```python
Decider = Annotated[User, Depends(require("handler", "team_lead"))]  # auth.py

@router.post("/{claim_id}/decision")
def decide(claim_id: uuid.UUID, body: DecisionIn, user: Decider, ...):
```

In .NET this is `[Authorize(Roles = "handler,team_lead")]` on a controller action;
`Depends(...)` is FastAPI's dependency injection, run before the endpoint.

What changed because of it:

* `DecisionIn` and `SpecialistIn` no longer carry `user` and `role`. **Who decided comes
  from the token**, never from the request body (a body can say anything).
* A customer asking for someone else's claim gets **404, not 403**, so nobody can find out
  which claim numbers exist.
* Customers get `CustomerClaimRead`: no internal `status`, but the open `question`.
* `HTTPBearer` adds an **Authorize** button to Swagger UI (`/docs`).
* `EventSource` and links cannot send headers, so `?token=` is accepted too. Fine for test
  users; with real tokens this becomes a short-lived ticket.

**Review:** run `test_who_may_do_what` and read each line: it is the permission table.

---

## Step 4. PDF upload (`claims_api/documents.py`)

`POST /claims/{id}/files` takes a multipart form: `kind` and `file`. The checks, in order:

1. At most 5 MB (read with a limit, so a 2 GB upload is never loaded whole).
2. Starts with `%PDF-`: the content decides, not the file name or the browser's type.
3. Not encrypted, at most 20 pages.
4. Has text. A scanned PDF has none and is refused with a clear message (OCR is Phase 3). So is a
   damaged PDF.
5. For a repair estimate: lines like `L1 Replace rear bumper 661.16 138.84` and a `Total`
   line; **the lines must add up to the total**, or the upload is refused.
6. The same file twice (same SHA-256) is refused with 409.

A good estimate replaces the claim's estimate lines, and in a draft also the amount
claimed. That is why migration `0005` lets a draft have `0.00` until its PDF arrives;
`submit` refuses a claim with no amount.

The file itself is stored in PostgreSQL (`claim_file.content`) for now: one database to
back up. In Phase 3 the files move to a Docker volume.

**Review:** open `data/samples/simple_pdf.py`: a PDF is just text objects and offsets.
Then change one amount in `make_samples.py`, run it, and upload: the total check refuses it.

---

## Step 5. The review agent (`agents/review.py`)

The `review` step now has two parts:

1. **Code checks** (week 3): quotes found in the clause text, kept lines add up, payout not
   above the amount claimed, a fraud score exists.
2. **The review agent** (new): a second model call reads the description, the estimate and
   the coverage assessment, and lists problems with a source:
   * `coverage`: the explanation contradicts its clause, a line removed without reason...
     These send the claim back to the coverage agent, **once** (`MAX_RECHECKS = 1`).
   * `other`: shown to the handler, no recheck.

It is advice, never a gate: if the model fails, the problem `Not reviewed by the model` is
added with the reason in plain words, and the claim continues. It only runs when a model wrote
the assessment (not for an inactive policy). Switch it off with `REVIEW_AGENT=false`.

**Why a second model at all?** Code can check that a quote exists; it cannot check that the
quote *means* what the explanation says. This is the plan's "reviewer" pattern (an LLM
as judge), kept small: it adds warnings, it never changes data or money.

**Review:** `test_review.py` has four tests, one per behaviour. Note that the recheck test
gives the reviewer the same doubt twice and still sees only one recheck.

---

## Step 6. Every model call recorded (`tracing.py`, table `agent_run`)

LangChain calls *callback handlers* around each model call, like a .NET
`DelegatingHandler` around `HttpClient`. `ModelCallRecorder` notes the step (LangGraph puts
`langgraph_node` in the metadata), the model, the tokens (`usage_metadata`) and the time.
The runner writes one `agent_run` row per call, **failed calls too**. It saves them together
with the audit row of each finished step, so stopping the worker does not lose them. Only
calls of the step that was cut off can be missing; that step runs again and records new ones.

* Staff see them on the claim page (*Model calls*) and at `GET /claims/{id}/agent-runs`.
* With `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` set, Langfuse's own handler is added
  next to ours and each call appears as a trace with its prompt and answer.

Why both? `agent_run` is ours: it is in the database, joins with claims, and answers "what
did this claim cost?" without another service. Langfuse is for looking inside prompts and
comparing runs.

---

## Step 7. The release gate (CI)

The `release-gate` job needs every other job (Python with the retrieval eval, .NET, web,
the Python-to-.NET MCP test, Docker images, the browser tests) and fails if any did not pass. Make it the one
required check for `main` in GitHub: *Settings → Branches → Add rule → Require status checks
→ Release gate*. Then nothing merges red.

---

## Since then

* `routes/claims.py` had grown to 560 lines and is now four files: `claims.py`, `files.py`,
  `workflow.py` and `events.py`.
* Browser tests click through the whole platform ([testing.md](../testing.md)).
* A claim that is not covered opens on *Reject*, so that paying it is a deliberate choice.
* Every model call has a time limit and an output limit.
* The estimate lines in a PDF follow the same rules as typed lines: a description of 2 to 500
  characters, at most 200 lines, and amounts that the database can store.
* The audit log holds IDs only, and the database checks it
  ([architecture.md, section 7](../architecture.md#what-the-permanent-history-keeps)).
* The review agent no longer sees the answer that it checks. It answers four questions, and code
  compares them with the assessment ([phase-3.md, step 7](phase-3.md)).
* Files are in a Docker volume, scans and photos are accepted, and the worker reads them
  ([Phase 3](phase-3.md)). The PDF code of step 4 is now in `services/documents`.
* Langfuse runs on your PC, with one session per claim ([Phase 4](phase-4.md)).
* Real sign-in with Keycloak replaced the test users, their `dev-...` tokens and the user
  picker ([phase 5](phase-5.md)).

## What is left after the first release

See the plan's section *AI features: built and planned*. Next in line: OCR for scanned PDFs,
deadlines and reminders (Phase 3), then reranking and query rewriting (Phase 4).
The model evals with qwen3:8b passed 3 of 5 then. New prompts and more checks in code came on
23 December; the results are in [evals/README.md](../../evals/README.md#results-with-qwen38b).
