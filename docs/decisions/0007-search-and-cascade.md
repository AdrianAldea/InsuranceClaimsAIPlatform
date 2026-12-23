# 7. Better search and a second model: only what the test claims prove

Date: 2026-12-23. Status: proposed. The parts that need a model are still to be measured.

## Context

The plan names five ways to get better answers: a real embedding model, reranking, one rewritten
search, a stronger second model, and prompt caching. Each costs time per claim or memory on the
PC. The plan's rule is that each one must beat the plain hybrid search on the test claims, or it
is dropped.

## What was measured without a model

`ml/retrieval/compare.py`, 75 test claims, of which 29 need a clause that is not a cover clause
(cover clauses are always sent, so they prove nothing):

| Method | Recall@8 | MRR | nDCG@8 | Needed clauses that reach the agent | Clauses sent |
| --- | --- | --- | --- | --- | --- |
| Words only | 66% | 0.34 | 0.40 | 94% | 8.5 |
| Meaning only, hashing | 62% | 0.40 | 0.44 | 92% | 10.5 |
| Meaning only, MiniLM | 79% | 0.39 | 0.47 | 99% | 8.9 |
| **Hybrid with hashing (today)** | 69% | 0.43 | 0.48 | 96% | 9.9 |
| Hybrid with MiniLM | 79% | 0.37 | 0.45 | 98% | 8.8 |
| The whole wording | | | | 100% | 19 |

* 29 claims are few: one claim more or less is 3 points. No difference between the hybrid methods
  is large enough to be sure of.
* A wording has only 19 clauses, about 1,100 tokens. Sending all of them misses nothing, and makes
  the start of the prompt the same for every claim, which prompt caching needs. The question
  is whether qwen3:8b gets confused by the clauses it does not need.

## Decision so far

* **Hybrid search with the hashing embedder stays the default.** It reaches the plan's target of 95%.
* **Three settings, all off**, so each can be measured with the release gate and switched on when it wins:
  `MAX_CLAUSES=20` (the whole wording), `QUERY_REWRITE=true` and `STRONG_CHAT_MODEL=...`.
  `workflow/cascade.py` has the order in which they help.
* **Prompt caching needs no setting.** The instructions and the clauses come first in every
  message and the claim comes last, so Ollama can skip the part it has just read.
* **The price of the cascade:** a claim where everything goes wrong takes up to 12 model calls instead
  of 7, and Ollama has to swap two models if both don't fit on the graphics card.

## Still to do

* Reranking with a cross-encoder: `ml.retrieval.compare --rerank`.
* The three settings with qwen3:8b on the PC. What does not win is removed from the code.
