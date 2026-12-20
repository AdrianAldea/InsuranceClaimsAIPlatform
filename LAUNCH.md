# How to launch the app

These steps are written for Windows with PowerShell. They also work on macOS and Linux
(use the same commands in a terminal).

## 1. Install the tools once

| Tool | Why | How to check |
| --- | --- | --- |
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) | Runs the database and all services | `docker --version` |
| [Git](https://git-scm.com/download/win) | Gets the code | `git --version` |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | Python package manager; also installs Python 3.13 for you | `uv --version` |
| [.NET 10 SDK](https://dotnet.microsoft.com/download/dotnet/10.0) | Builds the policy service outside Docker | `dotnet --list-sdks` |
| Visual Studio 2026 or VS Code | Reading and debugging the code | |

Install uv in PowerShell with:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Only Docker Desktop is needed to **run** the app. uv and .NET are needed to run the tests
and to work on the code.

## 2. Get the code

```powershell
cd C:\Users\<you>\source\repos
git clone https://github.com/AdrianAldea/InsuranceClaimsAIPlatform.git
cd InsuranceClaimsAIPlatform
```

Until the first pull request is merged, the week 1 code is on a branch:

```powershell
git fetch origin
git switch claude/project-thread-398anl
```

## 3. Start everything with Docker

Start Docker Desktop first, then:

```powershell
docker compose up --build
```

The first run downloads images and builds the code, so it takes a few minutes. You will see
the logs of all services. It is ready when the `api` log shows `Uvicorn running on http://0.0.0.0:8000`.

| What | Where |
| --- | --- |
| API page where you can try every request (Swagger UI) | http://localhost:8000/docs |
| API health | http://localhost:8000/health/ready |
| Policy service health | http://localhost:5080/health/live |
| Policy service MCP endpoint | http://localhost:5080/mcp |
| Database | `localhost:5432`, user `claims`, password `claims`, database `claims` |

To run in the background instead, add `-d`: `docker compose up --build -d`.
See the logs with `docker compose logs -f api`.

## 4. Try it

### Create Ana's claim

Open http://localhost:8000/docs, choose **POST /claims**, then **Try it out**, and send the
example body. Or in PowerShell:

```powershell
$body = @{
  policy_number  = "POL-2026-0042"
  incident_date  = "2026-11-14"
  description    = "My parked car was hit in the supermarket car park. Rear bumper damaged."
  amount_claimed = "1840.00"
} | ConvertTo-Json

$claim = Invoke-RestMethod -Method Post -Uri http://localhost:8000/claims -Body $body -ContentType "application/json"
$claim
Invoke-RestMethod http://localhost:8000/claims/$($claim.id)
```

You get back `reference: CLM-1001` and `status: draft`.

### Ask the policy service a question over MCP

```powershell
uv sync --all-packages
uv run python -m claims_worker.policy_client POL-2026-0042 2026-11-14
uv run python -m claims_worker.policy_client POL-2025-0117 2026-02-10
```

The second policy was bought in June 2025, so a February 2026 incident still uses the
2025 wording (`COMP-2025`). This is the rule that the policy search depends on.

You can also explore the tools visually with the MCP Inspector (needs Node.js):

```powershell
npx @modelcontextprotocol/inspector
```

Choose transport **Streamable HTTP** and URL `http://localhost:5080/mcp`.

### Look inside the database

```powershell
docker compose exec db psql -U claims -d claims -c "select number, status, policy_number, amount_claimed from claim;"
```

## 5. Policy search and the coverage agent (week 2)

With `docker compose up` running (it applies the new database migration on start; after
pulling week 2, run `docker compose up -d --build` once):

```powershell
# Load the policy wordings into PostgreSQL. Run it again after editing data/policies.
uv run python -m claims_worker.retrieval.loader

# Search one wording version, the way the agent does.
uv run python -m claims_worker.retrieval.search COMP-2026 "someone hit my parked car and drove off"

# The search eval over the ready test claims (the CI release gate).
uv run python -m claims_worker.evals retrieval
```

By default these use the offline hashing embedder: no account, no cost.

### Optional: a real model on your PC with Ollama

```powershell
winget install Ollama.Ollama
ollama pull qwen3:8b            # chat model, about 5 GB
ollama pull nomic-embed-text    # embedding model
$env:LLM_PROVIDER = "ollama"; $env:EMBEDDING_PROVIDER = "ollama"
uv run python -m claims_worker.retrieval.loader   # embeds every clause again with the new model
uv run python -m claims_worker.evals full         # policy service + search + model + payout
```

For Azure OpenAI, set `LLM_PROVIDER=azure`, `EMBEDDING_PROVIDER=azure` and the
`AZURE_OPENAI_*` lines from `.env.example` instead.

## 6. Run the tests

With `docker compose up` running (the API tests use its database):

```powershell
uv sync --all-packages
uv run pytest -v                       # Python: payout, API, search, coverage agent
dotnet test --solution services/policy-service/PolicyService.slnx   # .NET: MCP tools
```

The Python-to-.NET MCP tests run when you ask for them:

```powershell
$env:RUN_INTEGRATION = "1"; uv run pytest services/worker/tests/test_policy_client_integration.py -v
Remove-Item Env:RUN_INTEGRATION
```

The same checks that run on GitHub:

```powershell
uv run ruff check .          # lint
uv run ruff format --check . # formatting
uv run mypy services         # types
```

## 7. Work on the code without Docker

Keep only the database in Docker, and run the rest from your editor so you can debug:

```powershell
docker compose up -d db
Copy-Item .env.example .env
uv run alembic -c services/api/alembic.ini upgrade head
uv run uvicorn claims_api.main:app --reload --app-dir services/api/src
```

`--reload` restarts the API every time you save a file.

For the .NET service, open `InsuranceClaimsAIPlatform.slnx` in Visual Studio and press F5,
or run:

```powershell
dotnet run --project services/policy-service/src/PolicyService --urls http://localhost:5080
```

## 8. Stop and reset

```powershell
docker compose down        # stop, keep the data
docker compose down -v     # stop and delete the database (start from empty)
```

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `port is already allocated` | Another program uses 5432, 8000 or 5080. Stop it, or change the left-hand port in `compose.yaml` |
| `Cannot connect to the Docker daemon` | Start Docker Desktop and wait until it says it is running |
| API tests fail with `database "claims_test" does not exist` | The database volume is older than the init script. Run `docker compose down -v`, then `up` again |
| `uv` is not recognised | Close and reopen PowerShell after installing uv |
| Changes in code don't appear in Docker | Rebuild: `docker compose up --build` |
