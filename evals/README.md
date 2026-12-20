# Test claims

`claims/` holds 20 test claims. Each file has the claim as it arrives (policy, incident
date, description, documents, estimate lines) and the expected result, written by hand
before the system runs: wording version, coverage answer, clauses that must be cited,
lines not paid, payout amount.

* `status: ready`: used by the evals. C01 to C05 are filled-in examples.
* `status: todo`: skipped until someone writes the expected result.

Run them:

```powershell
uv run python -m claims_worker.evals retrieval   # search only, offline; CI release gate
uv run python -m claims_worker.evals full        # policy service + search + model + payout
```

The retrieval eval fails CI when a clause that must be cited is not in the top 8 results.
