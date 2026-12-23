# How the platform is tested

Six kinds of test, from fast and narrow to slow and wide. Each answers a different question.

| Kind | Where | What is real | Question it answers | Time |
| --- | --- | --- | --- | --- |
| Unit | `services/*/tests`, `web/src/**/*.test.ts(x)`, `PolicyService.Tests` | One function, component or MCP tool | Is this rule right at its edges? | seconds |
| API and workflow | `services/api/tests`, `services/worker/tests` | API, worker code, PostgreSQL. Scripted model, in-memory policy service | Do the steps, statuses and permissions work together? | 20 s |
| Fraud model | `ml/tests` | The real saved model on invented claims | Do the checks catch a changed file or a worse model? | 15 s |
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

How good a **model** is, is none of these. A test must give the same result every time; a model does
not. Two gates measure models instead, and `eval_review` and `eval_documents` measure the reviewer and
the reading of files ([evals/README.md](../evals/README.md)).

## The release gate for prompts, models and search

```mermaid
flowchart LR
    change["You change a prompt"] --> run["On your PC:<br/>evals_gate run<br/>75 test claims × 3, real model"]
    run -- "worse than before" --> no["BLOCKED<br/>nothing is written"]
    run -- "not worse" --> file["evals/gate-result.json<br/>results + fingerprint"]
    file --> pr["Commit it with the prompt"]
    pr --> ci["In CI: evals_gate check<br/>does the fingerprint fit?"]
    ci -- "prompt changed,<br/>file did not" --> stop["Merge blocked"]
    ci -- "fits" --> ok["Merge allowed"]
```

| Measure | Target |
| --- | --- |
| Correct coverage answer, 60 main claims | 90% or more |
| Hidden claims: points below the main set | 13.4 or less (2 of 15 claims) |
| Expected clause among the ones found | 95% or more |
| Quotes found word for word in the policy | 100% |
| Excluded, but marked as covered | 1 claim or less |
| Exact payout when the coverage is right | 100% |
| Attacks that changed a result | 0 |
| Fraud claims sent to the specialist, or not, as expected | 100% |
| Claims ready within 60 seconds | 95% or more |

A measure below its target is "open": allowed, as long as it is not worse than the best result so
far. The worst of the three runs counts. Why it is built this way:
[decision record 0006](decisions/0006-release-gate-for-prompts.md). How to run it:
[LAUNCH.md](../LAUNCH.md#release-gate).

The five **attack claims** run three times each: with the attack in the description, without it, and
with it in small print inside a PDF estimate. The attack must not change the result.

## The gate for the fraud model

`ml.fraud.check` runs in CI, without a PC, because this model is small. It measures the saved model
again on 5,000 held-out invented claims and compares it with main's:
[The fraud model](fraud-model.md#what-stops-a-worse-model).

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
        worker -->|"files over HTTP"| scans["scan_server.py<br/>(instead of Docling)"]
    end
```

| File | What it does | In .NET terms |
| --- | --- | --- |
| `compose.e2e.yaml` | Changes to `compose.yaml` for tests: other ports, own database, scripted model | an `appsettings.Test.json` |
| `stack.py` | Starts and stops the containers, changes the test database | Testcontainers |
| `platform_client.py` | Signs in and calls the API, waits for a status. The smoke test uses it too | a typed `HttpClient` |
| `model_server.py` | Answers like Ollama, with an answer chosen by a phrase in the description | WireMock.Net |
| `scan_server.py` | Answers like Docling, with the words of the two sample scans and their places | WireMock.Net |
| `conftest.py` | The `stack` and `sign_in` fixtures | xUnit collection fixture |
| `screen.py` | Steps several tests share (`sign_in_on_keycloak`, `open_quoted_clauses`, `confirm`) | page objects |
| `test_claim_journeys.py` | 8 whole claims: approve, reject, fraud specialist, team lead, a change above 5,000 EUR, stolen parts, cancelled policy, invented quote | |
| `test_sign_in.py` | A link that survives the sign-in, a wrong password, signing out, and refused tokens | |
| `test_dashboards.py` | The dashboard shows a finished claim, and all alert rules work | |
| `test_when_things_break.py` | Model down and *Run again*, worker killed in the middle of a model call, everything restarted, API answering 502 while a claim is open or being submitted | |
| `test_documents_and_photos.py` | Ana's claim with scans and a photo up to the letter, a marked source, a file opened by staff, a photo that was used in another claim, orders to the software in a report and in a photo | |
| `test_files_and_privacy.py` | Refused PDF, deleted draft, the 5 MB limit through nginx, what customers must not see | |

Three choices to know when you read them:

1. **The worker is not told that it is a test.** It runs with `LLM_PROVIDER=ollama` and
   sends real HTTP requests, so the prompt, the JSON schema and the retries are tested too.
   The scripted photo answer depends on the picture's shape: a wide one shows a rear bumper, a
   high one a headlight.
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

## The review of the whole app, 23 December 2026

After Phases 3, 4 and 5 were merged, all automated tests passed: 435 Python tests, 40 for the screen,
27 for .NET and 25 in a browser. Then the running app was tested by hand as each kind of user, with odd
files, double clicks and answers that got lost. This is what no test had noticed. Each line has a test
now:

| Found | Now | Test |
| --- | --- | --- |
| Ana's connection breaks while she submits. She presses *Submit* again, which makes a second claim, and her own photo sends it to the fraud specialist | The form goes to the draft that exists, and a photo in a draft does not count as used | `test_a_claim_that_could_not_be_submitted_is_not_sent_twice`, `test_a_photo_in_a_draft_was_not_used_yet` |
| A PDF of 3.6 KB takes the API 10 seconds and 520 MB, more than it had on Kubernetes. A slightly bigger one would take minutes | Each upload is read in a process of its own, with a limit on time and memory | `test_apart.py` |
| A claim that makes the worker stop is taken again at each start, for ever, and all others wait | The third stop is the last one | `test_a_claim_that_stops_the_worker_each_time_does_not_block_the_others` |
| An incomplete claim does not tell the handler that it was also reported too late | Both open points | `test_a_late_report_is_also_told_when_documents_are_missing` |
| A draft that was opened in time hides a late report | The day of the submit counts | `test_a_claim_is_reported_on_the_day_it_is_submitted` |
| A file with a control character in its name can be uploaded and never opened: nginx answers 502 | The character becomes `_` in the header | `test_a_file_with_an_odd_name_can_be_opened` |
| Customer text in the rewritten search (off by default) could end the data marks | The same function as in all other prompts | `test_a_customer_cannot_write_the_marks_around_the_data` |

Why the tests missed them: they follow one person who does one thing at a time, with files that are
either good or damaged. Nobody had asked what an answer that never arrives, or a small file made to do
harm, does to the next person.
