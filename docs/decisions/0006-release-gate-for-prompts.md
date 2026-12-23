# 6. A release gate for prompts, although CI has no model

Date: 2026-12-23. Status: accepted.

## Context

A prompt is as much part of the program as the code, and one changed sentence can make qwen3:8b
wrong about a kind of claim it used to get right. The unit tests cannot see that: they use scripted
answers. The test claims can, but they need the model, and the model runs on one PC. GitHub's free
runners have no GPU; a full run there would take many hours.

## Decision

* **The run happens on the PC, the check in CI.** `evals_gate run` sends all 60 + 15 test claims
  through the real workflow, three times, and writes `evals/gate-result.json`. That file is
  committed with the change.
* **CI compares fingerprints.** The file holds a hash of everything that decides what the model is
  asked: prompts, answer formats, the agents' code, the search, the policy wordings and the models'
  names with their call options. When one of them changes and the file does not, CI fails. Comments and
  layout do not count, so documenting the code needs no new run. The workflow's steps
  (`workflow/nodes.py`) do not count either: tests with scripted answers check them.
* **Not worse, instead of good enough.** Each measure has the plan's target and a small tolerance.
  Below the target is allowed ("open") as long as it is not worse than the best result so far. If
  only the target counted, a project that starts at 80% could never merge an improvement to 85%.
* **The worst of three runs counts**, because the same question does not always get the same answer.
  With qwen3:8b in Ollama it almost always does, so one run is a good first look.
* **What claims cannot show has its own cases.** The test claims have no planted mistakes for the
  review agent and no files to read. Two short evals run with them: 30 assessments, 20 with an
  error, and 13 documents and photos. They come first, so that a model that was never downloaded
  shows in the first minute.
* **A part that could not be measured gives no number**, and the gate says which one. The classifier
  for hidden instructions is not counted: it is not an agent, and its cases (G in
  `evals/documents/cases.yaml`) run with `eval_documents`.
* **Attacks are compared with the same claim without the attack.** The model may be wrong
  about a claim; the attack text must not be the reason.
* **15 claims are hidden.** The report never names them. A big gap between them and the 60 shows that
  a prompt was written to fit the test claims.

## Consequences

* A bad prompt cannot be merged by accident, but the gate trusts whoever commits the result file.
  Someone who edits the numbers by hand gets past it. The file is in the pull request, so the
  reviewer sees it.
* A change to a prompt costs one to four hours on the PC. `evals/night-run.ps1` does it at night, and
  a stopped run goes on where it was. When Ollama, Keycloak, the policy service or the database is
  gone, the run stops instead of writing down wrong answers.
* To accept a worse result on purpose, for example when the claims became harder:
  `evals_gate run --new-baseline "the reason"`. The reason is kept in the file.
