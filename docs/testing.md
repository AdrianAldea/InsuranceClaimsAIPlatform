# How the platform is tested

Five kinds of test, from fast and narrow to slow and wide. Each answers a different question.

| Kind | Where | What is real | Question it answers | Time |
| --- | --- | --- | --- | --- |
| Unit | `services/*/tests`, `web/src/**/*.test.ts(x)`, `PolicyService.Tests` | One function, component or MCP tool | Is this rule right at its edges? | seconds |
| API and workflow | `services/api/tests`, `services/worker/tests` | API, worker code, PostgreSQL. Scripted model, in-memory policy service | Do the steps, statuses and permissions work together? | 20 s |
| Contract | `test_policy_client_integration.py` | The Python MCP client, the .NET service and Keycloak | Do both sides still agree? | seconds |
| End to end | `e2e/` | Everything in Docker, and a browser. Only the model's answers are fixed | Can a person really do it? | 3 min |
| Smoke | `infra/kind/test_smoke.py` | Everything, on a new Kubernetes cluster | Does a new environment work after the install? ([Kubernetes](kubernetes.md#7-the-check-on-github)) | seconds, after the install |

Test files are named after what they check. What several of them share is in `conftest.py`
(fixtures, found by pytest on its own) and in `workflow_helpers.py` for the worker.

**Signing in.** The API tests replace the check of the token
(`services/api/tests/support/fake_sign_in.py`), so `as_user("ana")` needs no Keycloak. The check
itself has its own tests with real signed tokens: a changed one, an old one, one from another
place, one without a signature (`test_sign_in.py`, and `AccessTests.cs` for the policy service).
The end-to-end tests use the real Keycloak and type the password on its page.

How good the **model** is, is none of these: `claims_worker.evals` measures that. A test must
give the same result every time; a model does not.

## The end-to-end tests

```mermaid
flowchart LR
    pytest["pytest + Playwright"] -->|clicks| web["web (nginx + React)<br/>:3100"]
    pytest -->|looks| grafana
    pytest -->|"PUT /mode<br/>ok, down, hang"| model
    pytest -->|"stops and starts containers"| platform
    subgraph platform["Compose project claims-e2e"]
        web --> api[API] --> db[(PostgreSQL)]
        web --> keycloak[Keycloak]
        grafana["Grafana<br/>:3101"] --> db
        worker[worker] --> db
        worker -->|MCP| policy[".NET policy service"]
        worker -->|"OpenAI API over HTTP"| model["model_server.py<br/>(instead of Ollama)"]
    end
```

| File | What it does | In .NET terms |
| --- | --- | --- |
| `compose.e2e.yaml` | Changes to `compose.yaml` for tests: other ports, own database, scripted model | an `appsettings.Test.json` |
| `stack.py` | Starts and stops the containers, changes the test database | Testcontainers |
| `platform_client.py` | Signs in and calls the API, waits for a status. The smoke test uses it too | a typed `HttpClient` |
| `model_server.py` | Answers like Ollama, with an answer chosen by a phrase in the description | WireMock.Net |
| `conftest.py` | The `stack` and `sign_in` fixtures | xUnit collection fixture |
| `screen.py` | Steps several tests share (`sign_in_on_keycloak`, `open_quoted_clauses`, `confirm`) | page objects |
| `test_claim_journeys.py` | 8 whole claims: approve, reject, fraud specialist, team lead, a change above 5,000 EUR, stolen parts, cancelled policy, invented quote | |
| `test_sign_in.py` | A link that survives the sign-in, a wrong password, signing out, and refused tokens | |
| `test_dashboards.py` | The dashboard shows a finished claim, and all alert rules work | |
| `test_when_things_break.py` | Model down and *Run again*, worker killed in the middle of a model call, everything restarted, API answering 502 | |
| `test_files_and_privacy.py` | Refused PDF, deleted draft, the 5 MB limit through nginx, what customers must not see | |

Three choices to know when you read them:

1. **The worker is not told that it is a test.** It runs with `LLM_PROVIDER=ollama` and
   sends real HTTP requests, so the prompt, the JSON schema and the retries are tested too.
2. **`sign_in("Ana")` and `sign_in("Adrian")` are two separate windows** on one claim. Ana's
   page has to change by itself when Adrian decides, which tests the live updates.
3. **No fixed sleeps.** `expect(...)` and `wait_until(...)` go on as soon as the app is ready.
   The 30 s and 60 s waits between a failed job's attempts are skipped by changing
   `run_after` in the test database.

To add a scenario: add a phrase with its answers to `SCENARIOS` in `model_server.py`, then
use the phrase in a claim's description. Quotes must exist in `data/policies`, because the
worker checks them.

## The test review of 22 December 2026

All 93 Python and 12 web tests passed and covered 89% of the Python lines. Coverage only
says that a line *ran*, not that a test would notice if it were wrong. So 24 rules were
broken on purpose, one at a time (mutation testing; Stryker.NET does this for C#). **Only 1
of the 24 was noticed.** Examples that no test noticed:

* any customer could read another customer's files and estimate, by address;
* a handler could decide a claim that needs the team lead;
* two fraud rules switched off; "above 5,000 EUR" changed to "5,000 or more";
* two jobs of one claim running at the same time.

The code was right in all of these; nothing protected it from a later mistake. All 23 now
have a test: `services/api/tests/test_access_rules.py` and
`services/worker/tests/test_rules_and_limits.py`. The contract test also compares the
in-memory policy service with the .NET one, because every other worker test trusts it.

Bugs found while writing the tests, now fixed:

1. **Open pages stopped updating after an API restart.** On a 502 from nginx the browser
   gives up on live updates for good. The page looked fine and never changed again
   (`web/src/hooks.ts`). A page that met the 502 while loading kept its error message even
   after the API was back (`ClaimPage.tsx`).
2. **Live updates for a claim you may not see answered 200 and then broke off**, instead of
   404, and the browser tried again every few seconds. No data was sent (`routes/events.py`).

The retrieval check then covered 5 of 20 test claims; since 23 December it covers all of them.
Their expected results wait for Adrian's check.
