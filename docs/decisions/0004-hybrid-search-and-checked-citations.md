# 4. Hybrid search per wording version, and citations checked in code

Date: 2026-12-20. Status: accepted.

## Context

Coverage answers must rest on the clauses of the wording that applied on the incident
date. Policy wordings mix plain language ("someone hit my parked car") with exact terms
(VAT, windscreen, clause numbers). Language models sometimes paraphrase or invent clauses.

## Decision

* One clause is one chunk, with a contextual header before embedding.
* Search runs vector search (pgvector) and full-text search (PostgreSQL tsvector) and
  merges them with Reciprocal Rank Fusion (k = 60), filtered to one wording version.
  Clauses referred to by the top results are added, up to 8 in total.
* Everything stays in PostgreSQL: no separate vector database for a few hundred clauses.
* The coverage agent answers in a fixed schema. Code checks every quote (6 words or more,
  copied exactly from a returned clause), allows one retry, then hands over to a person.
* The model never sees amounts; payout stays in code (ADR 2).

## Consequences

* One database to back up and secure; transactions cover clauses and claims together.
* Tests and CI use a hashing embedder and a scripted model: free and repeatable, but they
  test plumbing, not answer quality. Quality is measured by the `full` eval with a real model.
* A reranker, query rewriting and GraphRAG are later additions (plan, Phase 9), to be
  justified by eval results.
