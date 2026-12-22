# 5. Job table, LangGraph checkpointer and an append-only audit log

Date: 2026-12-21. Status: accepted.

## Context

A claim pauses for people (customer, specialist, handler) for hours or days, and must
survive worker restarts. Every step must be explainable later (requirement F10).

## Decision

* The API and the worker talk through a PostgreSQL job table, taken with
  `FOR UPDATE SKIP LOCKED`. Azure Service Bus replaces it later behind the same idea.
* The workflow state is saved by LangGraph's `PostgresSaver`, with the claim id as the
  thread id. A paused claim holds no process.
* The runner, not the steps, writes the audit log and the claim status, after each step
  has finished. Steps that pause do nothing before `interrupt()`.
* `audit_event` is append-only, enforced by database triggers.
* Decisions carry the recommendation version; a stale version gets `409 Conflict`.

## Consequences

* One database for everything in the first release: simple to run, back up and test.
* Polling (job table, live events) costs a query a second; LISTEN/NOTIFY or Service Bus
  remove it when it matters.
* Renaming a step while claims are paused breaks them; open claims must finish first.
