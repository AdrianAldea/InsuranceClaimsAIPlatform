# Architecture

The diagrams use Mermaid. GitHub draws them automatically. In VS Code, install the
"Markdown Preview Mermaid Support" extension and open the preview (Ctrl+Shift+V).

## 1. What runs after week 1

```mermaid
flowchart LR
    you([You: browser, PowerShell or Swagger UI])

    subgraph compose["docker compose up"]
        api["Claims API<br/>Python, FastAPI<br/>:8000"]
        migrate["migrate<br/>Alembic, runs once"]
        db[("PostgreSQL 16<br/>+ pgvector<br/>:5432")]
        policy["Policy service<br/>.NET 10, MCP server<br/>:5080/mcp"]
    end

    worker["Worker package<br/>payout rules<br/>MCP client"]

    you -- "HTTP JSON<br/>POST /claims" --> api
    api -- "SQL (SQLAlchemy)" --> db
    migrate -- "creates tables" --> db
    worker -- "MCP over HTTP<br/>get_policy, get_limits ..." --> policy
```

In week 1 the worker is a Python package, not yet a running service: its payout rules
and its MCP client are used by tests and by a demo command. It becomes a running service
with the LangGraph workflow in week 3.

## 2. Creating a claim, step by step

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant F as FastAPI route<br/>routes/claims.py
    participant P as Pydantic<br/>schemas.py
    participant S as SQLAlchemy session<br/>db.py
    participant D as PostgreSQL

    C->>F: POST /claims {policy_number, incident_date, ...}
    F->>P: validate body as ClaimCreate
    alt invalid (negative amount, future date ...)
        P-->>C: 422 with the reasons
    end
    F->>S: session.add(Claim(...)), commit()
    S->>D: INSERT INTO claim ... (number from claim_number_seq)
    D-->>S: row with number 1001, timestamps
    F-->>C: 201 ClaimRead {reference: "CLM-1001", status: "draft"}
```

## 3. Python asks the .NET policy service a question over MCP

```mermaid
sequenceDiagram
    autonumber
    participant W as Python worker<br/>policy_client.py
    participant M as .NET policy service<br/>/mcp endpoint
    participant T as PolicyTools.cs
    participant St as InMemoryPolicyStore<br/>seed.json

    W->>M: server/discover (which protocol versions?)
    M-->>W: 2026-07-28, tools capability
    W->>M: tools/call get_policy {policyNumber, onDate}
    M->>T: GetPolicy("POL-2025-0117", 2026-02-10)
    T->>St: FindPolicy, pick the term covering the date
    St-->>T: term 2025-06-01..2026-05-31, wording COMP-2025
    T-->>M: PolicyOnDate record
    M-->>W: structuredContent {"wordingVersion": "COMP-2025", ...}
```

No session is kept between calls: each request carries its protocol version, so any copy
of the policy service can answer it.

## 4. Assessing a claim's coverage (week 2)

```mermaid
sequenceDiagram
    autonumber
    participant W as Worker (pipeline.py)
    participant P as Policy service (.NET, MCP)
    participant DB as PostgreSQL
    participant M as Chat model
    W->>P: get_policy(POL-2026-0042, 2026-11-14)
    P-->>W: active, wording COMP-2026
    W->>DB: vector search + word search, only COMP-2026
    DB-->>W: up to 8 clauses (RRF + linked clauses)
    W->>M: claim (no amounts) + clauses
    M-->>W: CoverageResult: answer, removed lines, quotes
    W->>W: quote check (retry once, else "unclear")
    W->>P: get_limits
    P-->>W: limit 15000.00, excess 200.00
    W->>W: calculate_payout: 1400.00
```

## 5. The claim workflow (week 3)

```mermaid
flowchart LR
    browser([Customer / handler]) -- "POST submit, answers, decision" --> api["Claims API"]
    browser -. "GET /events (SSE)" .-> api
    api -- "change + job + audit row<br/>one transaction" --> db[("PostgreSQL<br/>claim_job, audit_event,<br/>recommendation, checkpoints")]
    worker["Worker<br/>runner.py + LangGraph"] -- "take job<br/>FOR UPDATE SKIP LOCKED" --> db
    worker -- "state after every step" --> db
    worker -- MCP --> policy["Policy service"]
    worker -- "chat + embeddings" --> llm["Ollama (default) or Azure OpenAI (optional)"]
```

The full graph and every step are explained in
[the week 3 walkthrough](walkthrough/week-3.md).

## 6. The first release (week 4)

```mermaid
flowchart LR
    subgraph compose["docker compose up --build"]
        web["Claims screen<br/>React + nginx<br/>:3000"]
        api["Claims API<br/>FastAPI :8000<br/>test-user sign-in"]
        db[("PostgreSQL<br/>claims, files, clauses,<br/>audit, jobs, agent_run,<br/>checkpoints")]
        worker["Agent worker<br/>LangGraph"]
        policy["Policy service<br/>.NET 10 MCP"]
    end
    browser([Ana / Adrian / Ioana / Radu]) -- "Bearer dev-name" --> web
    web -- "/api (proxy, SSE unbuffered)" --> api
    api -- "PDF upload: pypdf reads the estimate" --> db
    api --> db
    worker --> db
    worker -- MCP --> policy
    worker -- "chat + embeddings" --> llm["Ollama on your PC<br/>(Azure OpenAI optional)"]
    worker -. "traces, if keys set" .-> lf["Langfuse"]

    subgraph graph["Workflow inside the worker"]
        direction LR
        intake --> coverage & fraud --> payout --> review["review: code checks,<br/>then review agent"] --> decision["person decides"]
    end
```

| Who | Token | May |
| --- | --- | --- |
| Customer (Ana, Mihai, Elena, Radu Ilie) | `dev-ana` ... | Create, upload PDFs, submit and answer, on own policies only. Sees the customer status and the letter. |
| Handler (Adrian) | `dev-adrian` | See every claim, its files, recommendation, model calls and history; decide up to 5,000 EUR. |
| Team lead (Ioana) | `dev-ioana` | Same as a handler, and claims above 5,000 EUR. |
| Fraud specialist (Radu) | `dev-radu` | Give a finding on claims with a fraud score of 0.5 or more. |

Every step is explained in [the week 4 walkthrough](walkthrough/week-4.md).

## Folder map

| Folder | What it holds | Week |
| --- | --- | --- |
| `services/api` | FastAPI app, database models, migrations, API tests | 1 |
| `services/worker` | Payout and fraud rules, MCP client, policy search, agents, workflow graph, worker loop, evals | 1, 2, 3 |
| `services/policy-service` | .NET 10 MCP server, its tests | 1 |
| `data/policies` | Invented policy wordings, 2025 and 2026 (loaded by `claims_worker.retrieval.loader`) | 1, 2 |
| `infra/local` | Files used by Docker Compose | 1 |
| `evals` | Test claims with expected results | 2 |
| `web` | React claims screen (customer and staff) | 4 |
| `data/samples` | Sample PDFs (Ana's estimate and police report) and the script that makes them | 4 |
| `docs` | This page, the week walkthroughs, design decisions | 1 |
