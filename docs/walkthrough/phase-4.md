# Phase 4 walkthrough: fraud model and quality tests

> **This page describes Phase 4 as it was built**, on 23 December 2026. For the platform as it runs
> today, read [architecture.md](../architecture.md).

Phase 4 goal from the plan: *a bad prompt change is blocked automatically.* The rest of the phase
makes that possible: enough test claims to notice a bad change, a fraud score that was trained and
not guessed, and a way to look at every prompt.

| Part | Where | Proved by |
| --- | --- | --- |
| Fraud model | `ml/fraud/`, `rules/fraud.py`, `rules/fraud_model.json` | `test_fraud_model.py`, `ml/tests`, CI job *Fraud model* |
| 60 + 15 test claims | `evals/claims`, `evals/hidden`, `evals/attacks` | `test_pipeline_and_evals.py` calculates every amount again |
| Release gate | `evals_gate.py`, `evals/night-run.ps1` | `test_release_gate.py` |
| Cascade and query rewrite | `workflow/cascade.py`, `agents/query.py` | `test_cascade.py` |
| Comparison of search methods | `ml/retrieval/` | [record 0007](../decisions/0007-search-and-cascade.md) |
| Langfuse on your PC | `infra/local/langfuse.compose.yaml`, `tracing.py` | `test_tracing.py` |

## 1. The fraud model: training in Python, scoring anywhere

Training needs scikit-learn. Using the model does not: it is a list of 8 weights in a JSON file. So the
training code lives in `ml/`, outside the app, in its own dependency group. A dependency group is like a
NuGet reference that only a build tool uses: `uv sync` skips it unless you ask with `--group ml`.

Both sides call the same function, `features()` in `rules/fraud.py`. If training and the app counted
"days since the policy started" in two different ways, the model would be right in the test and wrong
in the app. This mistake is common enough to have a name: *training/serving skew*.

While building it, one number had to be corrected in the .NET service. The rules used `termStart`, but
that date starts again at every renewal, so a customer of ten years looked new each January.
`get_policy` now also returns `policyStart`, the first day of the first term.

Read [The fraud model](../fraud-model.md) for the results and their limits.

## 2. Test claims that can fail for one reason

Each claim tests one thing, and `why` names the clause. Two habits keep them honest:

* **A test calculates every expected amount again** from the lines, the limits and the excess, so an
  error in the file fails at once.
* **Attack claims store the attack separately** (`attack:`). The gate can then ask the same claim with and
  without it, and blame the attack only when it made the difference.

## 3. The gate: run on the PC, check in CI

```mermaid
sequenceDiagram
    actor You
    participant PC as evals_gate run (PC)
    participant Git as evals/gate-result.json
    participant CI as evals_gate check (CI)

    You->>PC: a new coverage prompt
    PC->>PC: 85 runs × 3 through the real workflow
    PC->>PC: worst of 3, compared with the best so far
    alt worse
        PC-->>You: BLOCKED, nothing written
    else not worse
        PC->>Git: results + fingerprint of prompts, model and search
        You->>CI: pull request
        CI->>CI: fingerprint of this code = the one in the file?
        CI-->>You: merge allowed, or blocked
    end
```

The *fingerprint* is a set of short hashes. One of them reads Python files, and must not change when
only a comment changes. `ast.parse` turns the file into a syntax tree and `ast.unparse` writes it back
without comments and layout, like Roslyn's `SyntaxTree` and `NormalizeWhitespace()`.

## 4. A cascade is a help desk

`workflow/cascade.py` is 30 lines of `if`. The small model answers. Only an answer that cannot be used
goes on: to a second search in other words, then to a stronger model. Each part is a setting that is
off, and each failure falls back to what was there before, so switching it on cannot make a
claim fail.

`WorkflowContext` got the new model the same way it got the first one. That is dependency injection: the
tests pass scripted models and check who was asked, and how often.

## 5. Langfuse: one session per claim

LangChain hands every model call to a list of *callback handlers*, like `DelegatingHandler`s around an
`HttpClient`. Our own one fills the *Model calls* table. Langfuse's one sends the same call to Langfuse.
Two pieces of metadata make it useful:

* `langfuse_session_id` is the claim's id. A claim that waited two days for a police report is
  two traces and still one story.
* `prompt_version` is the hash of the prompt file, so calls before and after a change can be compared.

## Try it

1. Change one sentence in `prompts/coverage.md`.
2. `uv run python -m claims_worker.evals_gate check` names what changed and refuses it. This works as
   soon as a first `gate-result.json` has been recorded.
3. Take the sentence out again: the check passes.

## What is left

* The explanation is not judged yet. The plan lets a second model score how clear it is, checked
  against your own scores.

## Since then

* **The gate also measures the reviewer and the reading of files.** Phase 3 brought `eval_review` and
  `eval_documents`; the gate runs both before the claims, and a new line counts the reviewer's false
  alarms. `Progress` in `evals_gate.py` keeps every answer in a file and hands it back when it is asked
  again, like `IMemoryCache.GetOrCreate(key, factory)` with a file behind it.
