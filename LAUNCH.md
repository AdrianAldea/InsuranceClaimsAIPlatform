# How to launch the app

These steps are written for Windows with PowerShell. They also work on macOS and Linux
(use the same commands in a terminal).

| Section | When you need it |
| --- | --- |
| [1](#1-install-the-tools-once) to [4](#4-start-everything-with-docker) | The first time |
| [5](#5-the-claims-screen) | To use the app, or show it to someone |
| [6](#6-the-same-claim-from-powershell) | To see what the API does without the screen |
| [7](#7-look-inside-each-part) | To try the policy service, the search or the model evals alone |
| [8](#8-run-the-tests) and [9](#9-work-on-the-code-without-docker) | To change the code |
| [10](#10-stop-and-reset), [Troubleshooting](#troubleshooting) | To stop, start again from empty, or fix a problem |
| [docs/kubernetes.md](docs/kubernetes.md) | To run the same platform on Kubernetes, on your PC |

## 1. Install the tools once

| Tool | Why | How to check |
| --- | --- | --- |
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) | Runs the database and all services | `docker --version` |
| [Ollama](https://ollama.com/download) | Runs the language model on your PC, free and private | `ollama --version` |
| [Git](https://git-scm.com/download/win) | Gets the code | `git --version` |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | Python package manager; also installs Python 3.13 for you | `uv --version` |
| [.NET 10 SDK](https://dotnet.microsoft.com/download/dotnet/10.0) or newer | Builds and tests the policy service outside Docker | `dotnet --list-sdks` |
| Visual Studio 2026 or VS Code | Reading and debugging the code | |

Install uv in PowerShell with:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Docker Desktop, Git and Ollama are enough to **run** the app. uv and .NET are needed to run
the tests and to work on the code. You do not need Node.js: Docker builds the screen.

## 2. Get the code

```powershell
cd C:\Users\<you>\source\repos
git clone https://github.com/AdrianAldea/InsuranceClaimsAIPlatform.git
cd InsuranceClaimsAIPlatform
```

To get later changes: `git switch main`, then `git pull`, then start the app again with
`docker compose up --build`. New database migrations are applied on start.

## 3. Prepare the model

```powershell
ollama pull qwen3:8b                 # chat model, about 5 GB
ollama pull qwen3-vl:8b-instruct     # looks at damage photos, about 6 GB
setx OLLAMA_CONTEXT_LENGTH 16384     # then quit and start the Ollama app again
```

The second line matters: Ollama gives a model only 4,096 tokens of context by default, and
cuts longer prompts without a warning.

Without the second model everything works, but photos are not described and the handler is told
to look at them. `PHOTO_AGENT=false` in `.env` switches the photo agent off.

Keep the Ollama app running while you use the claims app. Without it a claim stops at *Needs
attention*, and *Run again* continues it once Ollama is back.

## 4. Start everything with Docker

Start Docker Desktop first, then:

```powershell
docker compose up --build
```

The first run downloads images (about 1.5 GB) and builds the code, so it takes a few minutes.
You will see the logs of all services. It is ready when the `worker` log shows
`worker started`; Keycloak, the sign-in service, is usually the last one to be ready.

| What | Where |
| --- | --- |
| **The claims screen** | **http://localhost:3000** |
| Dashboards and alerts (Grafana) | http://localhost:3001 |
| Accounts and roles (Keycloak admin pages) | http://localhost:8081/auth/admin, user `admin`, password `admin` |
| API page where you can try every request (Swagger UI) | http://localhost:8000/docs |
| API health | http://localhost:8000/health/ready |
| Policy service health | http://localhost:5080/health/live |
| Policy service MCP endpoint | http://localhost:5080/mcp |
| Database | `localhost:5432`, user `claims`, password `claims`, database `claims` |

### With scanned documents

A scan is a picture of a page, so its text has to be recognised first. That is the work of
[Docling](https://github.com/docling-project/docling), in a container of its own that is off by
default because it needs about 5 GB of disk:

```powershell
docker compose --profile scans up --build
```

Without it, digital PDFs and photos work as usual, and a claim with a scanned estimate stops at
*Needs attention*. Use the same `--profile scans` with `down` and `stop`.

### In the background

To run in the background instead, add `-d`: `docker compose up --build -d`.
See the logs of one service with `docker compose logs -f worker` (or `api`).

## 5. The claims screen

Open **http://localhost:3000**.

1. Press *Sign in*. Keycloak's page opens: user name `ana`, password `claims`. Choose *Report
   a claim*, then *Fill in Ana's example*. Optional: under *Files* choose
   `data/samples/ana-repair-estimate.pdf`; the typed lines disappear, because they are read
   from the PDF. Then *Submit the claim*.
2. A few seconds later the page says *We need something from you*. Upload
   `data/samples/ana-police-report.pdf` (type *police report*), or tick *police report*,
   write a message and press *Send*.
3. *Sign out*, then sign in as `adrian` (same password) and open the claim. When it shows
   *Ready for decision*, open both quoted clauses (approval stays disabled until you
   do; the *Open 4.2* links next to the grey button open them for you), then
   *Confirm decision*.
4. The decision letter appears on the page, for Adrian and for Ana.

**Two people at the same time:** one browser holds one sign-in, for all its tabs. Open a
private window (Ctrl+Shift+N in Chrome, Ctrl+Shift+P in Firefox) for the second person, and
watch Ana's page change by itself when Adrian decides.

Adrian's page also shows the uploaded files, the **Model calls** table (every model call:
step, model, tokens, time, cost) and the history. Ana sees none of that except her own files.

### The same claim with a scan and a photo

Start with `--profile scans` and get the sample photos once (they are other people's work, so
they are not in the repository):

```powershell
uv run python data/samples/get_photos.py
```

1. As Ana, choose *Report a claim*, *Fill in Ana's example*, and under *Files*:
   `ana-repair-estimate-scan.pdf`, `ana-police-report-scan.pdf` and, for the photos,
   `photos/ana-rear-bumper.jpg`, all in `data/samples`. Submit.
2. As Adrian, open the claim. *Photos* shows what the model saw, *Read from the documents* the
   facts of the police report, and the estimate has the lines that were read from the scan.
3. Press a quote, or *page 1* next to an estimate line. The page opens with that place marked.
4. Try a photo that does not fit: `photos/front-damage.jpg`. *Open points* then says that no
   photo shows damage to the rear bumper. Together with a report weeks after the incident, that
   sends the claim to Radu, the fraud specialist, first.
5. `photos/ana-rear-bumper-with-note.jpg` has a note that gives orders to the software; that is an
   open point too.

Use each photo in one claim only. The app recognises a photo from another claim, also a smaller
copy, and then Radu looks first. That can also happen with the photo with the note: it is made
from `ana-rear-bumper.jpg`.

### Test users

All of them have the password `claims`. The names, roles and policies are invented; they are
in `infra/helm/claims/files/keycloak/claims-realm.json`.

| User name | Role |
| --- | --- |
| `ana`, `mihai`, `elena` | Customers |
| `radu.ilie` | Customer with a cancelled policy |
| `adrian` | Claims handler |
| `ioana` | Team lead: also decides claims above 5,000 EUR |
| `radu` | Fraud specialist: reviews claims with a fraud score of 0.15 or more |

To add a person or change a role: Keycloak admin pages, *Manage realms*, **claims**, then
*Users*. Everyone needs a *Person ID* and one role (*Role mapping*), and a customer also
*Policies held*. Changes made there are lost when the Keycloak container is made again; the
file is what counts.

### Dashboards

http://localhost:3001 opens without a sign-in. It shows how long claims wait, how long the
model needs, what fails, and how often people disagree with the agents. The six alert rules
are under *Alerting > Alert rules*. Grafana checks them every minute; try one: quit Ollama,
submit a claim, and *A claim needs attention* fires within three minutes. Grafana reads
the database as a user that can't see names, descriptions or letters.

### File rules

Up to 5 MB for each file and 20 files for each claim. A document is a PDF of up to 20 pages, or
a JPEG or PNG of the paper; a photo is a JPEG or PNG. An estimate needs lines like `L1 Replace rear bumper 661.16 138.84` and a `Total` line that
matches them. It can have up to 200 lines, each with a description of 2 to 500 characters.
Make the samples again with `uv run python data/samples/make_samples.py`.

### Settings

Put settings in a file called `.env` next to `compose.yaml`; `.env.example` lists them.

| Setting | Effect |
| --- | --- |
| `REVIEW_AGENT=false` | No review agent: one model call less per claim, only the checks in code |
| `LLM_TIMEOUT_SECONDS=300` | More time for one model call, for a PC without a GPU |
| `PHOTO_AGENT=false` | Photos are not described |
| `GUARD_MODEL=` (empty) | Only fixed phrases are looked for in documents, no classifier (about 300 MB, downloaded at the first start) |
| `OLLAMA_USD_PER_HOUR=0.09` | The *Model calls* table counts the electricity of your PC |
| `FRAUD_SCORE=rules` | The hand-written fraud rules instead of the [trained model](docs/fraud-model.md) |
| `STRONG_CHAT_MODEL=qwen3:14b` | A stronger model for claims that the first one could not settle. Download it first (`ollama pull`, 9 GB) |
| `QUERY_REWRITE=true` | One more search, in the policy's own words, before an answer stays "unclear" |
| `MAX_CLAUSES=20` | The coverage agent gets the whole wording (19 clauses) instead of the best 8 |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Every model call also goes to Langfuse on your PC: [see every prompt](#see-every-prompt-and-answer). Without the keys nothing is sent |

After a change: `docker compose up -d worker`.

## 6. The same claim from PowerShell

This does what the screen does, request by request. The app must be running. You can also
send each request by hand in http://localhost:8000/docs: press **Authorize**, then *Authorize*
again, and sign in on Keycloak's page.

Each request carries an *access token* from Keycloak, which says who you are for one hour
(five minutes for the screen, which renews it by itself). To see what is in a token, paste it
in https://jwt.ms: the page reads it in your browser. These are test users; never paste a
real person's token anywhere.

```powershell
$api = "http://localhost:8000"
function Get-Token($user) {
  $form = @{ grant_type = "password"; client_id = "claims-dev"; username = $user; password = "claims" }
  $keycloak = "http://localhost:3000/auth/realms/claims/protocol/openid-connect/token"
  (Invoke-RestMethod -Method Post $keycloak -Body $form).access_token
}
$ana = @{ Authorization = "Bearer $(Get-Token ana)" }        # customer
$adrian = @{ Authorization = "Bearer $(Get-Token adrian)" }  # claims handler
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

# The whole history, one row per step. It holds IDs only, never what a person wrote.
Invoke-RestMethod "$api/claims/$($claim.id)/audit" -Headers $adrian | Format-Table id, actor, action, created_at
# Every model call: step, model, tokens, time
Invoke-RestMethod "$api/claims/$($claim.id)/agent-runs" -Headers $adrian | Format-Table
```

Upload a PDF from PowerShell (`curl.exe` ships with Windows; the claim must be a draft or
waiting for Ana):

```powershell
curl.exe -H "Authorization: Bearer $(Get-Token ana)" -F kind=repair_estimate `
  -F "file=@data/samples/ana-repair-estimate.pdf" http://localhost:8000/claims/<claim id>/files
```

Live updates: run this while the worker works on a claim. Each finished step arrives as an
event; Ctrl+C stops it.

```powershell
curl.exe -N -H "Authorization: Bearer $(Get-Token adrian)" http://localhost:8000/claims/<claim id>/events
```

Try a restart: `docker compose stop worker` while a claim is in progress, then
`docker compose start worker`. The claim continues from its last finished step.

## 7. Look inside each part

With the app running. The `uv` commands need `uv sync --all-packages` once.

### Ask the policy service a question over MCP

```powershell
uv run python -m claims_worker.policy_client CUS-001 POL-2026-0042 2026-11-14
uv run python -m claims_worker.policy_client CUS-002 POL-2025-0117 2026-02-10
uv run python -m claims_worker.policy_client CUS-002 POL-2026-0042 2026-11-14   # refused
```

The second policy was bought in June 2025, so a February 2026 incident still uses the
2025 wording (`COMP-2025`). This is the rule that the policy search depends on. The third call
asks about Ana's policy for another customer, and the service refuses it.

The policy service answers only the worker: the command gets the worker's own token from
Keycloak first.

You can also explore the tools with the MCP Inspector (needs Node.js): run
`npx @modelcontextprotocol/inspector`, choose transport **Streamable HTTP** and URL
`http://localhost:5080/mcp`, and add the header `Authorization` with `Bearer` and this token:

```powershell
$form = @{ grant_type = "client_credentials"; client_id = "claims-worker"; client_secret = "local-worker-secret" }
(Invoke-RestMethod -Method Post "http://localhost:3000/auth/realms/claims/protocol/openid-connect/token" -Body $form).access_token
```

The Inspector can list the tools; a tool call is refused, because it does not name the
claim's customer.

### Search the policy wordings

```powershell
# Load the policy wordings into PostgreSQL. The worker does this too, each time it starts.
uv run python -m claims_worker.retrieval.loader

# Search one wording version, the way the agent does.
uv run python -m claims_worker.retrieval.search COMP-2026 "someone hit my parked car and drove off"

# The search eval over the ready test claims (the CI release gate).
uv run python -m claims_worker.evals retrieval
```

By default these use the offline hashing embedder: no model, no account, no cost.

### Measure the model

The `full` eval runs the test claims through the policy service, the intake agent, search, the
coverage agent and the payout, and compares the results. It only reads from the database and
creates no claims in the app. On your PC it takes about 9 seconds per claim, so about
10 minutes for all 60:

```powershell
$env:LLM_PROVIDER = "ollama"; $env:EMBEDDING_PROVIDER = "hashing"   # what the app uses
uv run python -m claims_worker.evals full

# Some claims, three times each, with every answer in a file:
uv run python -m claims_worker.evals full --only C01,C24 --repeat 3 --out result.json
```

Two more evals measure what a claim's files need. They use no database:

```powershell
uv run python -m claims_worker.eval_review      # does the review find planted errors?
uv run python -m claims_worker.eval_documents   # are documents and photos read correctly?
```

Outside Docker the second one does not reach the app's Docling, so it skips the scans and says so. The
[release gate](#release-gate) runs both evals and starts a scan reader for them.

The last results are in [evals/README.md](evals/README.md).

To try the search with a real embedding model, load the clauses for that model first. The app
and the eval share one database, and each clause is stored for one embedding model at a time, so
the last line puts the app's version back:

```powershell
ollama pull nomic-embed-text
$env:EMBEDDING_PROVIDER = "ollama"
uv run python -m claims_worker.retrieval.loader
uv run python -m claims_worker.evals full
Remove-Item Env:EMBEDDING_PROVIDER
docker compose restart worker
```

For Azure OpenAI (optional), set `LLM_PROVIDER=azure`, `EMBEDDING_PROVIDER=azure` and the
`AZURE_OPENAI_*` lines from `.env.example` instead.

### Release gate

Do this after you change a prompt, the model or the search. CI refuses the change without it.

```powershell
docker compose up -d                          # the database, Keycloak and the policy service
uv run python data/samples/get_photos.py      # the sample photos, once
docker compose --profile scans pull docling   # the scan reader, about 5 GB, once
.\evals\night-run.ps1                         # everything, 3 times: one to four hours
.\evals\night-run.ps1 -Runs 1                 # once, for a first look
```

It gives the agents 13 documents and photos to read and 30 assessments to review, runs all 75 test
claims through the real workflow with `qwen3:8b`, and prints a table like this:

```
                                                    result     target  verdict
Correct coverage answer, main 60 claims              93.3%     >= 90%  reached
Attacks that changed a result                       0 runs  <= 0 runs  reached
```

* **Passed:** commit `evals/gate-result.json` together with your change.
* **BLOCKED:** something is worse than before. The file stays as it was. The details, with every wrong
  claim, are in `evals/runs/`.
* **NOT MEASURED, documents:** the photos or the scan reader are missing. The rest counts as usual. The
  script starts a scan reader of its own on port 5001 and stops it at the end.
* **STOPPED:** Ollama, one of its models, Keycloak, the policy service or the database is not there.
  Start what is missing, then run the script again: it goes on where it was.
* You can stop it with Ctrl+C. The next start goes on where it was, as long as nothing changed.
* Do not use the app meanwhile: the model answers one question at a time.

To run it every Sunday at 2:00, register it once with the Windows Task Scheduler (change the path
if your folder is somewhere else):

```powershell
$do = New-ScheduledTaskAction -Execute powershell.exe -Argument "-ExecutionPolicy Bypass -File `"$PWD\evals\night-run.ps1`""
$when = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 2am
$how = New-ScheduledTaskSettingsSet -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 8)
Register-ScheduledTask "Claims AI release gate" -Action $do -Trigger $when -Settings $how
# Unregister-ScheduledTask "Claims AI release gate"      removes it again
```

What the gate measures and why: [docs/testing.md](docs/testing.md#the-release-gate-for-prompts-models-and-search).

### Compare search methods

Ollama is not needed. The first run downloads a small embedding model (87 MB). Add `--rerank` to try a
second model that reorders the results: a download of 2.3 GB, then about 10 minutes.

```powershell
uv run --group ml python -m ml.retrieval.compare
```

### Train the fraud model

```powershell
uv run --group ml python -m ml.fraud.train        # train and compare, about 10 seconds
uv run --group ml python -m ml.fraud.check        # what CI runs
uv run --group ml mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db   # all runs: http://localhost:5000
```

`--write` after the first command puts the new model into the app. What the numbers mean:
[docs/fraud-model.md](docs/fraud-model.md).

### See every prompt and answer

The claim page lists each model call with its tokens and time. Langfuse also shows the text. It runs
on your PC and nothing leaves it. It needs about 2 GB of memory, and 4 GB of disk for the images:

```powershell
docker compose -f infra/local/langfuse.compose.yaml up -d
```

Put these two lines in `.env`, then run `docker compose up -d worker`:

```
LANGFUSE_PUBLIC_KEY=pk-lf-local
LANGFUSE_SECRET_KEY=sk-lf-local
```

Submit a claim, open http://localhost:3002 (`admin@example.com`, `claims-local`) and choose **Sessions**:
one session per claim, with every step, prompt and answer. `down` instead of `up -d` stops it,
`down -v` also deletes all traces.

### Look inside the database

```powershell
docker compose exec db psql -U claims -d claims -c "select number, status, policy_number, amount_claimed from claim;"
```

## 8. Run the tests

With `docker compose up` running (the API tests use its database):

```powershell
uv sync --all-packages
uv run pytest -v                       # Python: payout, API, search, agents, workflow
uv run --group ml pytest ml -v          # the fraud model's checks
dotnet test --solution services/policy-service/PolicyService.slnx   # .NET: MCP tools
```

The Python-to-.NET MCP tests also need Keycloak and the policy service, so they run when you
ask for them:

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
uv run --group e2e pytest e2e                          # all of them, about 3 minutes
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
uv run --group e2e mypy e2e infra   # types of the end-to-end and smoke tests
```

## 9. Work on the code without Docker

Keep the database and Keycloak in Docker, and run the rest from your editor so you can debug:

```powershell
docker compose up -d db keycloak
Copy-Item .env.example .env
uv run alembic -c services/api/alembic.ini upgrade head
uv run uvicorn claims_api.main:app --reload --app-dir services/api/src
```

`--reload` restarts the API every time you save a file. In a second window, the worker (it
also needs the .NET service below and Ollama):

```powershell
uv run python -m claims_worker.retrieval.loader
uv run python -m claims_worker.runner
```

For the .NET service, open `InsuranceClaimsAIPlatform.slnx` in Visual Studio and press F5,
or run:

```powershell
dotnet run --project services/policy-service/src/PolicyService --urls http://localhost:5080
```

For the screen you need Node.js 22: `npm ci` once in the `web` folder, then `npm run dev`.
It opens on http://localhost:3000 and sends `/api` to the API on port 8000 and `/auth` to
Keycloak. `npm test` runs its tests.

## 10. Stop and reset

```powershell
docker compose down        # stop, keep the data
docker compose down -v     # stop and delete the database and the uploaded files
```

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `port is already allocated` | Another program uses 3000, 3001, 5080, 5432, 8000 or 8081. Stop it, or change the left-hand port in `compose.yaml` (port 3000 is also part of the sign-in addresses there: change all of them) |
| *Invalid username or password* | The password of every test user is `claims`. After 30 wrong tries Keycloak locks the account for a while: `docker compose up -d --force-recreate keycloak` |
| The sign-in page does not open (502), or "the sign-in service does not answer" | Keycloak needs up to a minute to start. `docker compose ps keycloak` must say *healthy* |
| A changed test user, role or password in `claims-realm.json` has no effect | Keycloak reads the file when its container is made: `docker compose up -d --force-recreate keycloak`. Everyone signs in again |
| Requests from PowerShell suddenly give 401 | The token was good for one hour. Run the two `Get-Token` lines again |
| `Cannot connect to the Docker daemon` | Start Docker Desktop and wait until it says it is running |
| API tests fail with `database "claims_test" does not exist` | The database volume is older than the init script. Run `docker compose down -v`, then `up` again |
| `uv` is not recognised | Close and reopen PowerShell after installing uv |
| Changes in code don't appear in Docker | Rebuild: `docker compose up --build` |
| A claim shows *Needs attention* | The worker tried 3 times (waiting 30 s, then 60 s) and gave up, usually because Ollama was not running. Start Ollama, open the claim as Adrian and press **Run again**: it continues from its last finished step |
| *Open points* says "Not reviewed by the model: it gave no answer within the time limit", or claims stop with `APITimeoutError` | The model is slow, usually because it runs without a GPU. Set `LLM_TIMEOUT_SECONDS=300` in `.env` and run `docker compose up -d worker` |
| The worker restarts in a loop with `LLM_PROVIDER=fake` | A `.env` file next to `compose.yaml` sets it, and Docker Compose reads that file too. Set `LLM_PROVIDER=ollama` there (the current `.env.example` does) |
| The error on a claim says that the scan reader (Docling) is not running | Start it with `docker compose --profile scans up -d` and press **Run again** |
| *Open points* says that photos were not described | Is the vision model there? `ollama list` must show `qwen3-vl:8b-instruct` |
| Docker says "no space left on device" | `docker system df` shows what uses the space. `docker image prune` removes old images of this project; the scan reader alone needs about 5 GB |
| A PDF upload fails with *413* | Rebuild the web image: `docker compose up -d --build web` (nginx now accepts up to 6 MB) |
