"""Agent worker for the claims platform.

* ``runner.py``    the worker process: takes jobs and runs the workflow.
* ``workflow/``    the LangGraph graph, its steps, its state and the letters.
* ``agents/``      the intake, coverage and review agents, and the query rewrite; their prompts
  are in ``prompts/``.
* ``retrieval/``   loads the policy wordings and searches them.
* ``rules/``       payout and fraud score. This package never imports an AI library: money is
  calculated by plain, tested code (see docs/decisions/0002-payout-in-code.md).
* ``policy_client.py`` calls the .NET policy service over MCP; ``service_token.py`` signs the
  worker in for that.
* ``tracing.py``   records every model call, for the claim page and for Langfuse.
* ``evals.py``     runs the test claims in evals/ and compares the results.
* ``evals_gate.py``  the release gate: may a changed prompt, model or search go live?
"""
