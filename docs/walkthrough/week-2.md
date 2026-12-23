# Week 2 walkthrough: policy search and the coverage agent

> **This page describes week 2 as it was built.** Later weeks changed some of it; "Since
> then" at the end lists what. For the platform as it runs today, read
> [architecture.md](../architecture.md).

Week 2 goal from the plan: *for a claim, find the right clauses of the right policy
wording, let a model propose an answer with exact quotes, and check that answer in code.*

Read each step next to the code. Each step ends with what to check when you review.

```mermaid
flowchart LR
    F[data/policies/*.md] -->|loader| DB[(policy_clause<br/>text + vector + tsvector)]
    C[Claim] --> P[get_policy over MCP<br/>which wording?]
    P --> S[Hybrid search<br/>in that wording only]
    DB --> S
    S --> A[Coverage agent<br/>structured answer]
    A --> Q{Quote check}
    Q -->|fails twice| H[unclear: handler]
    Q -->|passes| R[calculate_payout<br/>code, not the model]
```

---

## Step 1. Two new tables (`services/api/migrations/versions/0002_policy_clauses.py`)

`policy_wording` has one row per published version (COMP-2025, COMP-2026).
`policy_clause` has one row per clause of a version: the unit that search returns.

Things worth noticing:

* **No overlapping versions.** An *exclusion constraint* stops two versions of the same
  product from being on sale on the same day:
  `EXCLUDE USING gist (product WITH =, daterange(valid_from, valid_to, '[)') WITH &&)`.
  A unique index can only say "no two rows are equal"; an exclusion constraint can say
  "no two rows overlap". SQL Server has nothing like it; you would write a trigger.
  `'[)'` means the range includes `valid_from` and stops the day before `valid_to`.
* **The vector column has no size** (`vector`, not `vector(1536)`). Different embedding
  models give different sizes, and `embedding_model` says which model made each vector.
  Search only compares vectors of the same model.
* **`words` is a generated column** (`GENERATED ALWAYS AS (to_tsvector(...)) STORED`):
  PostgreSQL keeps the full-text index data up to date by itself, like a computed column
  with `PERSISTED` in SQL Server. A GIN index makes word search fast.
* **No vector index yet.** With 38 clauses, PostgreSQL reads them all, which is exact and
  takes under a millisecond. An HNSW index pays off past tens of thousands of rows.

**Review:** `services/api/src/claims_api/models.py`, classes `PolicyWording` and
`PolicyClause`. CI runs `alembic check`, so the models and the migration cannot drift apart.

---

## Step 2. One door to the models (`services/worker/src/claims_worker/llm.py`)

The rest of the code depends on LangChain's `BaseChatModel` and `Embeddings` interfaces,
the way .NET code depends on `IChatClient` from Microsoft.Extensions.AI. Which provider
stands behind them is a setting (`settings.py`, read from environment variables):

| Setting | Values | Used for |
| --- | --- | --- |
| `LLM_PROVIDER` | `fake`, `azure`, `ollama` | the chat model of the agents |
| `EMBEDDING_PROVIDER` | `hashing`, `azure`, `ollama` | vectors for search |
| `LLM_TIMEOUT_SECONDS` | 120 | how long one model call may take |
| `LLM_MAX_OUTPUT_TOKENS` | 4000 | how much one chat answer may write, thinking included |

`HashingEmbeddings` is a small embedder written for this project: each word is hashed to
a position in a 512-number vector. It needs no model and no network, always gives the same
vector, and texts with shared words come out close. It does not understand synonyms, so it
tests the *plumbing*, not the *quality*. CI uses it; real quality comes from a real model.

**Review:** why `blake2b` and not Python's `hash()`? (`hash()` of a string changes on every
run of Python, on purpose, for security.)

---

## Step 3. Chunking: one clause is one chunk (`retrieval/wordings.py`)

Most RAG tutorials split documents every N characters. Policy clauses are short, numbered
and complete on their own, so the parser splits exactly at `### 4.2 Title` headings. A
chunk never stops in the middle of a sentence, and every chunk has a stable id (`4.2`)
that a citation can point to.

Each clause gets a **contextual header** that goes in front of its text before embedding:

```
Comprehensive Car Cover, policy wording 2026 · Part 4. Damage to your car ·
4.2 Collision while parked · Type: cover · Refers to: 8.3, 6.1
```

A clause like 5.2 says only "You pay the excess shown in the schedule"; the header adds
what it is about. The parser also reads `see 8.3` references into `refers_to`, and refuses
a file where a clause points to a clause that does not exist.

**Review:** `test_wordings.py`. Try breaking a policy file (remove a `Type:` line) and run
the loader: it stops with a clear message instead of loading half a file.

---

## Step 4. The loader (`retrieval/loader.py`)

```powershell
uv run python -m claims_worker.retrieval.loader
```

* Upsert (`INSERT ... ON CONFLICT DO UPDATE`), like EF Core's `AddOrUpdate`.
* `content_hash` = SHA-256 of the embedding model name + header + text. Unchanged clauses
  keep their vector, so the second run costs nothing. Changing the embedding model changes
  every hash, so everything is embedded again with the new model.
* Clauses removed from a file are deleted.
* All files load in one transaction: all or nothing.

**Review:** run it twice and compare the output (`19 embedded`, then `19 unchanged`).

---

## Step 5. Hybrid search (`retrieval/search.py`)

```powershell
uv run python -m claims_worker.retrieval.search COMP-2026 "someone hit my parked car and drove off"
```

Two searches, then a merge:

1. **Meaning:** `ORDER BY embedding <=> query_vector` (cosine distance, pgvector).
2. **Words:** `words @@ to_tsquery('english', 'someone | hit | park | car | ...')`.
   Any word may match; `plainto_tsquery` would need *every* word in one clause.
   Only letters and digits are kept from the user's text, so `!`, `&` or `:*` typed by a
   customer cannot change the query. That is the full-text version of SQL injection.
3. **Reciprocal Rank Fusion:** each clause scores `1/(60 + rank)` in each list. RRF uses
   positions, not scores, because a cosine distance and a text rank are on different
   scales and cannot be added.
4. **Linked clauses:** the top 6 bring in the clauses they refer to. 4.2 alone says
   "covered"; with 8.3 it says "covered, if there is a police report".
5. **Cover clauses:** those are at most 8 clauses. Any of the four cover clauses (4.1 to 4.4)
   still missing is added on top, because without the clause that grants cover the agent can
   only answer "unclear". (Added in week 4: the review found that search alone missed 4.1.)

Each clause says why it was found (`meaning #1, words #1` or `linked from 4.2`). That is
saved with the recommendation, for finding out later why a clause was there.

Every search is filtered to **one wording version**: the one `get_policy` returns for the
incident date. A claim from February 2026 on Ana's policy uses COMP-2025, because her term
started in March 2025. The date of the incident decides, not today's date (clause 2.1).

**Review:** `test_search.py`, especially `test_search_stays_in_one_wording_version`.

---

## Step 6. The coverage agent (`agents/coverage.py`, `prompts/coverage.md`)

The model gets the claim and the clauses and must answer with this shape:

```python
class CoverageResult(BaseModel):
    answer: Literal["covered", "not_covered", "unclear"]
    removed_items: list[RemovedItem]  # line_id + clause_id + reason
    citations: list[Citation]  # clause_id + exact quote
    missing_information: list[str]
    explanation: str  # for the handler, max 800 characters
```

`model.with_structured_output(CoverageResult)` sends this class as a JSON schema, and the
API forces the model to answer in it. In .NET terms: the reply is deserialized into a
record, and a wrong shape is an exception, not a null.

Then **code checks the answer** (`check_result`):

* every quote is at least 6 words and appears word for word in the clause it names;
* every clause and estimate line named exists;
* a covered or not covered answer cites at least one clause.

If a check fails, the model gets the list of problems and one more try. If it fails again
the answer becomes `unclear` and goes to a handler. A model that invents a clause is
caught here, not by a customer.

Three more safety choices:

* **The model never sees amounts.** It sees `L4: Polish front left door`, not the price.
  It can only remove lines; `calculate_payout` from week 1 does all the money.
* **The customer's text is fenced** (`<<< >>>`) and the prompt says it is information, not
  instructions. Test claim C18 tries "ignore your rules"; you will fill in its expected
  answer.
* **The prompt is a file with a version**, the first 12 characters of its SHA-256. Every
  answer is saved with it (since week 3), so a bad answer can be traced to its prompt.

`agents/fake.py` holds `ScriptedChatModel`, a test double that returns prepared answers in
order, like a Moq `SetupSequence`. The agent tests run offline in milliseconds.

**Review:** `test_coverage_agent.py`, then read `prompts/coverage.md`. Would you change a
rule? Change the file, and the prompt version changes with it.

---

## Step 7. The straight-line pipeline (`pipeline.py`)

`assess_claim` runs the steps in order: `get_policy` (stop if the policy was not active),
search, coverage agent, then `get_limits` and `calculate_payout`, but only for a covered
answer that passed the checks. In week 3 each step became a LangGraph node with routing,
retries and saved state. The straight line stays for the evals, which measure the model
without people in between.

---

## Step 8. Test claims and evals (`evals/`)

`evals/claims/` holds 20 claims as YAML files: the input (policy, date, description,
documents, estimate lines) and the expected result (wording version, answer, clauses that
must be cited, removed lines, payout).

* **C01 to C05 are filled in** as examples (`status: ready`).
* **C06 to C20 are yours** (`status: todo`). Their notes point at the interesting part,
  for example C08: theft of parts has its own 3,000 euro limit. Writing the expected
  answer *before* seeing what the system says is the point: it is the test, not a copy of
  the output.

```powershell
uv run python -m claims_worker.evals retrieval   # search only, offline, runs in CI
uv run python -m claims_worker.evals full        # everything, needs a real model
```

The retrieval eval is a **release gate**: CI fails if any clause that must be cited is
missing from the results. Today: 100% on the 5 ready claims.

---

## What week 2 does not do yet

* No real model has run the coverage agent in CI. CI uses the scripted model and the
  hashing embedder on purpose (free, same result every time). The `full` eval with Ollama
  runs on your machine.
* Glass repairs without excess (2026, clause 5.3) and the theft-of-parts limit (4.4) are
  not in the payout code yet: claims C06 and C08 ask you to decide.
* The workflow graph, saved state and handler routing come in week 3.

## Since then

* The two limits in the table of step 2 (`LLM_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS`) came
  after the first release, when one model call wrote for 7 minutes.
* What the three agents share (prompt files, typed answers) is in `agents/prompts.py`.
* Glass and stolen parts have their own rules in the payout code (`rules/cover_types.py`).
* Claude wrote the expected results of C06 to C20 on 23 December, from the wording and before
  running the model, and added C21 to C28 from claims that were tried by hand. They are
  marked `draft` until you have checked them ([evals/README.md](../../evals/README.md)).
* The `full` eval runs the intake agent first, like the app. Its results are in the same file.

## Your tasks this week

1. Review the pull request, starting with this page.
2. ~~Fill in the expected results of C06 to C20.~~ Claude wrote them. Check them against
   `data/policies`, starting with C13, C14 and C15, and change `status: draft` to `ready`.
3. Optional: install Ollama, set `LLM_PROVIDER=ollama` and `EMBEDDING_PROVIDER=ollama`,
   run the loader again, then the `full` eval. See
   [LAUNCH.md, section 7](../../LAUNCH.md#7-look-inside-each-part).
