# Test claims

`claims/` holds the test claims. Each file has the claim as it arrives (policy, incident date,
description, documents, estimate lines) and the expected result, written before the system runs.

| Key | Meaning |
| --- | --- |
| `group` | `simple`, `limits` (exclusions and limits), `missing`, `fraud` or `attack` |
| `status` | `ready`: Adrian has checked the expected result. `draft`: Claude wrote it and Adrian has not checked it yet; it runs like the others and the report counts it. `todo`: skipped |
| `why` | The reason for the expected result, with the clause |
| `expected.answer` | `covered`, `not_covered` or `unclear` |
| `expected.cover_type` | Which limit and excess apply ([rules](../docs/architecture.md#which-limit-and-excess-apply)) |
| `expected.must_cite` | Clauses that search must return and the answer must quote |
| `expected.removed_lines`, `expected.payout` | Lines that are not paid, and the exact amount |
| `expected.missing` | Documents the customer is asked for; no coverage answer yet |
| `expected.policy_status`, `expected.country` | Only where the claim is about them |

To check a draft: read the claim and its `why`, open the clause in `data/policies`, and change
`status: draft` to `ready`, or correct the expected result. A test recalculates every expected
amount from the policy data, so a wrong sum fails at once.

## Run them

```powershell
uv run python -m claims_worker.evals retrieval   # search only, offline; CI release gate
uv run python -m claims_worker.evals full        # policy service, intake, search, model, payout
```

The retrieval eval fails CI when search does not return a clause that must be cited. Cover
clauses are always returned, so for them it proves nothing; it matters for exclusions,
conditions and limits. How to run the full eval on your PC is in
[LAUNCH.md](../LAUNCH.md#measure-the-model).

The full eval follows the app: the intake agent runs first, and a missing document is found by
the checklist in code. The review agent and the people are not part of it.

## Three choices to check first

The wording does not settle these on its own, so another answer is possible:

* **C13, 2025 glass.** The 2025 wording says "the excess applies to every glass claim", so the
  normal excess of 300 EUR is taken, although Mihai's schedule also lists a glass excess of 150.
* **C14, reported after 45 days.** Clause 8.1 asks for notice within 30 days but does not say
  what happens after that. The claim is assessed as usual, and the person who decides is told
  that the report was late. The stricter choice is to answer "unclear" for every late report.
* **C08 and C28, stolen parts.** The 3,000 EUR limit is applied before the excess, like the
  cover limit (5.1). The most a customer gets is therefore 3,000 minus the excess.

## Planted errors for the reviewer

`review/cases.yaml` has 20 assessments. 14 have one planted error, such as the excess of another
cover, a part that no photo shows, or an explanation that contradicts its clause. 6 are right, to
count false alarms.

```powershell
uv run python -m claims_worker.eval_review --code-only   # checks in code, no model
uv run python -m claims_worker.eval_review --repeat 3    # with the review agent
```

An error counts as caught only when a problem names it. The target is 9 of 10.

## Documents and photos to read

`documents/cases.yaml` has 8 documents as text, 3 sample PDFs and the 5 [sample
photos](../data/samples/README.md). Each expected fact, damaged part and hidden order is a point.
So is each thing that must not be reported, because a model that names every part finds all damage.

```powershell
uv run python data/samples/get_photos.py                 # once
uv run python -m claims_worker.eval_documents            # what is not there is skipped
```
