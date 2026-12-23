# 5. Job table, LangGraph checkpointer and an append-only audit log

Date: 2026-12-21. Status: accepted. Updated 2026-12-22 (see the end).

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

## Update, 2026-12-22

* The project does not use Azure, so the job table stays. Service Bus is only part of the
  optional Azure work after Phase 10.
* A failed job waits 30 s, then 60 s, before its next attempt. After three attempts a handler
  or team lead can press *Run again*, which continues from the last finished step.
  (Since 2026-12-23 an attempt that ended because the worker stopped counts too. Before, a claim
  that made the worker stop was tried for ever and held up all others.)
* An answer carries the id of the pause it answers, so a repeated job cannot answer a later
  question by mistake.
* The log holds IDs, versions and fixed codes only. At first it held each step's full result,
  with the customer's answers and the letter, in rows that nobody can delete. A database
  constraint now refuses that (migration 0007), because two services write to the table. The
  texts stay in tables that are deleted with the claim. The same migration cleaned the older
  rows, once: Adrian chose that over leaving personal data in the log for good. Details in
  `docs/architecture.md`, section 7.
