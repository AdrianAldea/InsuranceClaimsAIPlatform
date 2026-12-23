# Week 1 walkthrough: foundations

> **This page describes week 1 as it was built.** Later weeks changed some of it; "Since
> then" at the end lists what. For the platform as it runs today, read
> [architecture.md](../architecture.md).

This page explains every step of week 1: what was built, why, and how it compares with
.NET. Read it next to the code. Each step ends with what to check when you review.

Week 1 goal from the plan: *every push runs the tests, the API can create a claim, and the
Python side can ask the .NET policy service questions over MCP.*

---

## Step 1. The repository layout

```
InsuranceClaimsAIPlatform/
├── pyproject.toml            Python workspace root (like a .sln for Python)
├── uv.lock                   exact versions of every Python package (commit it)
├── global.json               .NET SDK version and test runner
├── InsuranceClaimsAIPlatform.slnx   open this in Visual Studio
├── compose.yaml              starts everything locally
├── services/
│   ├── api/                  FastAPI claims API
│   ├── worker/               payout rules, MCP client (agents come in week 2-3)
│   └── policy-service/       .NET 10 MCP server
├── data/policies/            invented policy wordings
├── infra/local/              files Docker Compose needs
└── docs/                     architecture, walkthroughs, decisions
```

Later weeks added `evals/` (test claims), `web/` (the claims screen) and `e2e/` (browser
tests). The [folder map](../architecture.md#folder-map) lists everything.

**Why this shape.** Each service can be built, tested and deployed alone, but they share one
repository so one pull request can change an API and its caller together.

**Python workspaces, in .NET words.** `pyproject.toml` at the root is the solution. Each
`services/*/pyproject.toml` is a project (`.csproj`). `uv.lock` is like NuGet's
`packages.lock.json`: everyone, including CI and Docker, installs exactly the same versions.
`uv sync --all-packages` is `dotnet restore` for every project.

**Review:** open `pyproject.toml`. Note the `[tool.ruff]`, `[tool.mypy]` and `[tool.pytest]`
sections: lint, type and test settings live in one place, like `Directory.Build.props`.

---

## Step 2. The payout rules (`services/worker/src/claims_worker/rules/payout.py`)

**What.** One function, `calculate_payout`, that turns estimate lines into the amount to pay:

```
payout = max(min(sum of eligible lines (net - betterment + VAT), limit) - excess, 0)
```

**Why first.** It is the most important rule in the system (money), it needs no AI and no
database, and it is the easiest Python to learn from.

**Things to notice:**

1. `Decimal`, never `float`. `Decimal("0.1") + Decimal("0.2") == Decimal("0.3")` is true;
   with floats it is false. `EstimateLine` refuses floats outright (see `__post_init__`).
2. `@dataclass(frozen=True, slots=True)` makes an immutable value type, like a C# `record`.
3. Removed lines are given by **ID only**. The coverage agent (week 2) will say "remove line
   L7 because of clause 6.1", but it never says "remove 240 euro". The amount is always read
   from the line. That is how "the model never calculates money" is enforced.
4. Wrong input raises `ValueError` instead of producing a number: an unknown line ID, a
   repeated ID, a negative amount. A claim with a wrong input must stop, not pay.
5. `PayoutResult` returns every step (eligible total, removed total, excess applied, capped
   or not), so the handler screen can show where each euro went.

**Tests** (`services/worker/tests/test_payout.py`) cover Ana's example (1,840 − 240 − 200 =
1,400), the limit-before-excess order, an excess larger than the damage, betterment,
rounding, determinism over 100 runs, and every refused input.

**Python vs C#:** `def test_...()` with a plain `assert` replaces `[Fact]` and
`Assert.Equal`. `pytest.raises(ValueError, match="...")` replaces `Assert.Throws<T>`.

**Review:** try changing the order of the limit and the excess in `calculate_payout` and
run `uv run pytest services/worker -v`. One test fails and its name tells you why.

---

## Step 3. The claims API (`services/api/src/claims_api/`)

**What.** A FastAPI app with four endpoints:

| Request | What it does |
| --- | --- |
| `POST /claims` | Creates a draft claim and returns it with a number such as `CLM-1001` |
| `GET /claims/{id}` | Reads one claim |
| `GET /claims` | Lists the newest claims |
| `GET /health/live`, `/health/ready` | Health checks for Docker and Kubernetes |

**How the files map to .NET:**

| Python file | .NET equivalent | What it does |
| --- | --- | --- |
| `main.py` | `Program.cs` | Builds the app, adds routes |
| `routes/claims.py` | Minimal API handlers | One function per endpoint |
| `schemas.py` | DTO records + FluentValidation | Request/response shapes, validated on creation |
| `models.py` | EF Core entities | Database tables |
| `db.py` | `AddDbContext` (scoped) | One session per request |
| `config.py` | `IOptions<T>` | Settings from environment variables |

**Dependency injection.** `SessionDep = Annotated[Session, Depends(get_session)]` means
"call `get_session` for each request and pass the result in". `get_session` uses `yield`:
the code after `yield` runs when the request ends, so the session is always closed. This is
the scoped lifetime you know from ASP.NET Core.

**Validation.** `ClaimCreate` refuses a negative amount, more than two decimals, a future
incident date, a short description and a missing policy number. FastAPI answers 422 with
the reasons before the endpoint runs.

**Claim numbers.** `CLM-1001` comes from a PostgreSQL sequence, not from
`max(number) + 1`, so two claims created at the same time can never get the same number.

**Money in JSON.** The API returns `"amount_claimed": "1840.00"` as text. A JSON number would
become a float in many clients.

**Review:** start the app and open http://localhost:8000/docs. Every endpoint, its schema
and its validation rules come from the type hints alone. Compare with Swashbuckle attributes.

---

## Step 4. The database and migrations (`services/api/migrations/`)

**What.** Alembic, the Python counterpart of EF Core migrations. Migration `0001` enables
the `vector` extension (used from week 2 for policy search), creates the claim number
sequence, the `claim_status` enum and the `claim` table with a check that the amount is
positive (since week 4: not negative, because a draft waits for its estimate PDF).

**Commands:**

| EF Core | Alembic |
| --- | --- |
| `dotnet ef database update` | `uv run alembic -c services/api/alembic.ini upgrade head` |
| `dotnet ef migrations add X` | `uv run alembic -c services/api/alembic.ini revision --autogenerate -m "X"` |
| (none) | `uv run alembic -c services/api/alembic.ini check` fails if models and migrations differ |

CI runs `alembic check`, so a model change without a migration fails the build.

**Review:** compare `models.py` with `migrations/versions/0001_claim_table.py`. They describe
the same table twice: once for the app, once as the change script for the database.

---

## Step 5. Tests against a real database (`services/api/tests/`)

**What.** `conftest.py` (pytest's shared setup, like an xUnit fixture class) drops and
recreates the test database schema, runs all migrations once per test run, and empties the
`claim` table after each test. `TestClient` calls the app in memory, like
`WebApplicationFactory`.

**Why a real PostgreSQL.** An in-memory fake hides real problems: enum types, sequences,
numeric precision, constraints. Docker makes the real one cheap.

**Review:** run `uv run pytest services/api -v` with the database running.

---

## Step 6. Invented policy wordings (`data/policies/`)

**What.** Two versions of one product, Comprehensive 2025 and Comprehensive 2026, about 20
clauses each, written for this project. `data/policies/README.md` lists the differences.

**Why two versions.** The hardest part of the RAG design is using the wording that was valid
for the customer's policy term. The 2026 wording adds a police-report requirement for
parking damage by an unknown driver (clause 4.2), which is exactly what pauses Ana's claim.

**Format rules** (week 2 will parse these): one `### <number> <title>` heading per clause,
a `Type:` line, and references written as `see 6.1`.

**Review:** read clause 4.2 in both files. That one sentence is the difference between Ana's
claim continuing and pausing for a police report.

---

## Step 7. The .NET 10 policy service (`services/policy-service/`)

**What.** An ASP.NET Core app that is an MCP server at `/mcp`, built with the official MCP C#
SDK (`ModelContextProtocol.AspNetCore` 2.5.0). It owns customers, policies, policy terms and
claim history, loaded from `Data/seed.json` (invented). It offers four read-only tools:

| Tool | Answers |
| --- | --- |
| `get_policy` | Which product and wording version apply on a date, and whether the policy was in force |
| `get_limits` | Cover limit, excess, glass excess and theft-of-parts limit for that term |
| `get_claim_history` | Earlier claims for the customer or the car, and how many in the last 24 months |
| `check_vehicle` | Whether a registration matches the insured car |

**Things to notice:**

1. `[McpServerToolType]` and `[McpServerTool(Name = ..., ReadOnly = true, Idempotent = true,
   UseStructuredContent = true)]` turn ordinary methods into MCP tools. `[Description]` text
   is what an AI agent reads to decide which tool to use, so it is written for a reader.
2. Every tool returns a **record**. With `UseStructuredContent = true`, the SDK publishes a
   JSON schema for the output and sends typed JSON, not a paragraph of text.
3. Money is sent as text (`"15000.00"`), for the same reason as in the API.
4. Policy **terms** carry the wording version. Mihai bought his policy in June 2025, so an
   incident in February 2026 uses `COMP-2025`, although `COMP-2026` was published in January.
   The test `Term_bought_in_2025_keeps_the_2025_wording_after_new_year` proves it.
5. `IPolicyStore` is an interface (ports and adapters). The in-memory store can be swapped
   for a database later without touching the tools.
6. `TimeProvider` is injected so the 24-month window can be tested with a fixed date
   (`FakeTimeProvider`), instead of depending on the real clock.
7. The service is **stateless**: the current MCP specification (2026-07-28) removed sessions,
   so any copy of the service can answer any request.

**Tests** (`tests/PolicyService.Tests`, xUnit v3): 13 tests including both sides of the
changeover day (28 Feb uses 2025, 1 Mar uses 2026), cancelled policies and unknown policies.

**Review:** open `InsuranceClaimsAIPlatform.slnx` in Visual Studio, run the tests from Test
Explorer, then set a breakpoint in `GetPolicy` and call it with the Python demo (Step 8).

---

## Step 8. Python calls .NET over MCP (`services/worker/src/claims_worker/policy_client.py`)

**What.** A small client using the official MCP Python SDK (`mcp` 2.4.0). Each function opens
a connection, calls one tool and returns its structured result. In week 3, the agents will
use these functions as their tools.

```powershell
uv run python -m claims_worker.policy_client POL-2025-0117 2026-02-10
```

The client first calls `server/discover`, agrees on protocol version `2026-07-28`, then
calls the tool. See diagram 3 in `docs/architecture.md`.

**`async` in Python vs C#.** `async def` and `await` work like C# `Task` and `await`.
`asyncio.run(...)` is the entry point that runs an async function from normal code. One
difference: a blocking call inside async code (for example `time.sleep`) stops every other
task in that process, so async code must use async libraries.

**Integration test.** `test_policy_client_integration.py` runs the three calls against a
real running service. It is skipped locally unless `RUN_INTEGRATION=1`, and always runs in
CI, where the pipeline starts the .NET service first.

---

## Step 9. Docker and Docker Compose

**What.** `services/api/Dockerfile` and `services/policy-service/Dockerfile` build one image
each. `compose.yaml` starts four containers: the database, a one-shot `migrate` container
that applies migrations, the API and the policy service. `depends_on` with conditions
makes the API wait until the database is healthy and the migration has finished.

**Things to notice:**

1. Both images run as a normal user, not root.
2. The Python image copies the lock file first and installs dependencies before copying the
   code, so changing code does not reinstall every package (layer caching).
3. The .NET image uses the SDK image to build and the smaller ASP.NET image to run
   (multi-stage build).
4. `infra/local/init-test-db.sql` creates the `claims_test` database the first time the
   database container starts.

---

## Step 10. The CI pipeline (`.github/workflows/ci.yml`)

Four jobs run on every pull request, and on every push to `main`:

| Job | What it checks |
| --- | --- |
| Python | ruff lint and format, mypy strict types, pytest against a real PostgreSQL with pgvector, `alembic check` |
| .NET | `dotnet format` and all xUnit tests |
| Integration | Starts the .NET service, then runs the Python MCP tests against it |
| Docker images | `compose.yaml` is valid and both images build |

---

## What week 1 does not do yet

* No agents, no language model, no search: those start in week 2.
* No sign-in: test users with roles arrive in week 3.
* The worker is a package, not a running service, until week 3.
* The .NET data is in memory, loaded from a JSON file.

## Since then

* The API has many more endpoints, in six files under `routes/`.
* The worker is a running service, with a `Dockerfile` of its own (week 3).
* Test users with roles arrived in week 4, not week 3.
* CI also builds and tests the screen, runs the retrieval eval and the browser tests, and
  ends in one release gate (weeks 2 and 4, then [testing.md](../testing.md)).
* The policy service answers only the worker, about the claim's own customer. So the command in step 8
  starts with the customer now: `... claims_worker.policy_client CUS-002 POL-2025-0117 2026-02-10`
  ([phase 5](phase-5.md)).
* Azure is optional. The platform runs with Ollama on your PC.
* Stolen parts and glass have their own limit or excess. `rules/cover_types.py` picks both and
  passes them to `calculate_payout`, which did not change
  ([architecture.md, section 4](../architecture.md#which-limit-and-excess-apply)).

## Your tasks this week

1. Review the pull request, starting with `payout.py` and its tests.
2. Run the app with `LAUNCH.md` on your PC.
3. Optional practice: delete the body of `calculate_payout` and rewrite it yourself until
   the tests pass again.
4. ~~Request Azure OpenAI access, so it is ready by week 4.~~ No longer needed: the project
   does not use Azure.
