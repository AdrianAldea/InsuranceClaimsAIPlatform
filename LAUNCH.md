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

Every request needs a test user's token (week 4). In http://localhost:8000/docs press
**Authorize**, paste `dev-ana` and press *Authorize*. Then choose **POST /claims**, **Try it
out**, and send the example body. Or in PowerShell:

```powershell
$body = @{
  policy_number  = "POL-2026-0042"
  incident_date  = "2026-11-14"
  description    = "My parked car was hit in the supermarket car park. Rear bumper damaged."
  amount_claimed = "1840.00"
} | ConvertTo-Json

$ana = @{ Authorization = "Bearer dev-ana" }       # Ana, the customer
$claim = Invoke-RestMethod -Method Post -Uri http://localhost:8000/claims -Headers $ana -Body $body -ContentType "application/json"
$claim
Invoke-RestMethod http://localhost:8000/claims/$($claim.id) -Headers $ana
```

You get back `reference: CLM-1001` and `customer_status: Draft`. Ana is a customer, so she
never sees the internal `status`; with `-Headers @{ Authorization = "Bearer dev-adrian" }`
(the claims handler) you see `status: draft` as well.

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

Ollama gives a model only 4,096 tokens of context by default, and cuts longer prompts
without a warning. Give it more room once, then restart the Ollama app:

```powershell
setx OLLAMA_CONTEXT_LENGTH 16384
```

For Azure OpenAI, set `LLM_PROVIDER=azure`, `EMBEDDING_PROVIDER=azure` and the
`AZURE_OPENAI_*` lines from `.env.example` instead.

## 6. The claims screen (week 4)

Open **http://localhost:3000** after `docker compose up -d --build`. No Node.js is needed on
your PC: Docker builds the React app and serves it with nginx.

1. Sign in as **Ana Marin (customer)**, choose *Report a claim*, press *Fill in Ana's
   example*. Optional: under *PDF documents* choose `data/samples/ana-repair-estimate.pdf`;
   the typed lines disappear, because the API reads them from the PDF. Then *Submit the claim*.
2. A few seconds later the page says *We need something from you*. Upload
   `data/samples/ana-police-report.pdf` (type *police report*), or tick *police report*,
   write a message and press *Send*.
3. *Switch user* to **Adrian (claims handler)** and open the claim. When it shows
   *Ready for decision*, open both quoted clauses (approval stays disabled until you
   do; the *Open 4.2* links next to the grey button open them for you), then
   *Confirm decision*.
4. The decision letter appears on the page, for Adrian and for Ana.

Adrian's page also shows the uploaded files, the **Model calls** table (every model call:
step, model, tokens, time) and the history. Ana sees none of that.

Signing in picks a test user; the browser then sends `Authorization: Bearer dev-<name>` with
every request and the API checks the role. Tokens: `dev-ana`, `dev-mihai`, `dev-elena`,
`dev-radu.ilie` (customers), `dev-adrian` (handler), `dev-ioana` (team lead), `dev-radu`
(fraud specialist).

PDF rules: PDF only, up to 5 MB and 20 pages, with real text (a scanned PDF is refused with
a message). An estimate needs lines like `L1 Replace rear bumper 661.16 138.84` and a
`Total` line that matches them. Make the samples again with
`uv run python data/samples/make_samples.py`.

Upload from PowerShell (`curl.exe` ships with Windows; the claim must be a draft or
waiting for Ana):

```powershell
curl.exe -H "Authorization: Bearer dev-ana" -F kind=repair_estimate `
  -F "file=@data/samples/ana-repair-estimate.pdf" http://localhost:8000/claims/<claim id>/files
```

The review agent makes one more model call after the code checks. To switch it off, set
`REVIEW_AGENT=false` for the worker. To see every call in **Langfuse**, create a free
project at https://cloud.langfuse.com and set `LANGFUSE_PUBLIC_KEY` and
`LANGFUSE_SECRET_KEY` (in a `.env` file next to `compose.yaml`); without them nothing is sent.

Ioana (team lead) decides claims above 5,000 EUR; Radu (fraud specialist) reviews claims
with a fraud score of 0.5 or more. These are test users: anyone can pick any of them.

The worker needs Ollama running (section 5). Watch it with `docker compose logs -f worker`.

## 6b. The claim workflow from PowerShell (week 3)

The worker needs a chat model. The easiest is Ollama on your PC (section 5): start the
Ollama app, then:

```powershell
docker compose up -d --build     # now also starts the worker
docker compose logs -f worker    # watch it take jobs (Ctrl+C stops watching, not the worker)
```

Walk Ana's claim through every pause, in a second PowerShell window:

```powershell
$api = "http://localhost:8000"
$ana = @{ Authorization = "Bearer dev-ana" }        # customer
$adrian = @{ Authorization = "Bearer dev-adrian" }  # claims handler
$body = @{
  policy_number = "POL-2026-0042"; incident_date = "2026-11-14"; amount_claimed = "1840.00"
  description = "My parked car was hit overnight and the other driver drove off."
  documents = @("repair_estimate")
  estimate = @(
    @{ line_id = "L1"; description = "Replace rear bumper"; net = "661.16"; vat = "138.84" },
    @{ line_id = "L2"; description = "Paint rear bumper"; net = "495.87"; vat = "104.13" },
    @{ line_id = "L3"; description = "Labour for bumper replacement"; net = "165.29"; vat = "34.71" },
    @{ line_id = "L4"; description = "Polish front left door (not damaged)"; net = "198.35"; vat = "41.65" }
  )
} | ConvertTo-Json -Depth 5
$claim = Invoke-RestMethod -Method Post "$api/claims" -Headers $ana -ContentType "application/json" -Body $body
Invoke-RestMethod -Method Post "$api/claims/$($claim.id)/submit" -Headers $ana

# A few seconds later: waiting_for_customer (the 2026 wording needs a police report)
Invoke-RestMethod "$api/claims/$($claim.id)" -Headers $adrian | Select-Object reference, status, customer_status

$answer = @{ text = "Police report attached."; documents = @("police_report") } | ConvertTo-Json
Invoke-RestMethod -Method Post "$api/claims/$($claim.id)/answers" -Headers $ana -ContentType "application/json" -Body $answer

# Then: ready_for_decision. Read what the agents propose.
$rec = Invoke-RestMethod "$api/claims/$($claim.id)/recommendation" -Headers $adrian
$rec.payout; $rec.coverage.citations

# Who decides comes from the token, not from the body.
$decision = @{ recommendation_version = $rec.version; action = "approve" } | ConvertTo-Json
Invoke-RestMethod -Method Post "$api/claims/$($claim.id)/decision" -Headers $adrian -ContentType "application/json" -Body $decision

# The whole history, one row per step
Invoke-RestMethod "$api/claims/$($claim.id)/audit" -Headers $adrian | Format-Table id, actor, action, created_at
# Every model call: step, model, tokens, time
Invoke-RestMethod "$api/claims/$($claim.id)/agent-runs" -Headers $adrian | Format-Table
```

Live updates: open `http://localhost:8000/claims/<id>/events?token=dev-adrian` in a browser while the
worker runs. Each finished step arrives as an event.

Try a restart: `docker compose stop worker` while a claim is in progress, then
`docker compose start worker`. The claim continues from its last finished step.

## 7. Run the tests

With `docker compose up` running (the API tests use its database):

```powershell
uv sync --all-packages
uv run pytest -v                       # Python: payout, API, search, agents, workflow
dotnet test --solution services/policy-service/PolicyService.slnx   # .NET: MCP tools
```

The Python-to-.NET MCP tests run when you ask for them:

```powershell
$env:RUN_INTEGRATION = "1"; uv run pytest services/worker/tests/test_policy_client_integration.py -v
Remove-Item Env:RUN_INTEGRATION
```

### End-to-end tests in a browser

These start the whole platform in Docker and click through it as Ana, Adrian, Ioana and
Radu. Docker Desktop must be running; Ollama is not needed. Download the test browser once:

```powershell
uv run --group e2e playwright install chromium
```

Then:

```powershell
uv run --group e2e pytest e2e                          # all of them, about 2 minutes
uv run --group e2e pytest e2e -k approves_it --headed --slowmo 700   # watch one happen
```

They use their own database and ports (http://localhost:3100), so your app on port 3000
can stay open and your claims are not touched. The test database is deleted at the end; to
look at the test claims afterwards, set `$env:E2E_KEEP = "1"` first. When a test fails, a
screenshot of each window and all service logs are in `test-results/`.
[docs/testing.md](docs/testing.md) explains what each kind of test is for.

The same checks that run on GitHub:

```powershell
uv run ruff check .          # lint
uv run ruff format --check . # formatting
uv run mypy services         # types
uv run --group e2e mypy e2e  # types of the end-to-end tests
```

## 8. Work on the code without Docker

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

## 9. Stop and reset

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
| A claim shows *Needs attention* | The worker tried 3 times (waiting 30 s, then 60 s) and gave up, usually because Ollama was not running. Start Ollama, open the claim as Adrian and press **Run again**: it continues from its last finished step |
| *Open points* says "Not reviewed by the model: it gave no answer within the time limit", or claims stop with `APITimeoutError` | The model is slow, usually because it runs without a GPU. Set `LLM_TIMEOUT_SECONDS=300` in `.env` and run `docker compose up -d worker` |
| The worker restarts in a loop with `LLM_PROVIDER=fake` | A `.env` file next to `compose.yaml` sets it, and Docker Compose reads that file too. Set `LLM_PROVIDER=ollama` there (the current `.env.example` does) |
| A PDF upload fails with *413* | Rebuild the web image: `docker compose up -d --build web` (nginx now accepts up to 6 MB) |
