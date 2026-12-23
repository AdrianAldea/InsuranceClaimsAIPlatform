# Insurance claims AI platform

> **Getting started:** [LAUNCH.md](LAUNCH.md) explains how to run the app. The [week 1](docs/walkthrough/week-1.md), [week 2](docs/walkthrough/week-2.md), [week 3](docs/walkthrough/week-3.md) and [week 4](docs/walkthrough/week-4.md) walkthroughs explain the code step by step, [docs/architecture.md](docs/architecture.md) has the diagrams, [docs/testing.md](docs/testing.md) explains the tests, and [docs/kubernetes.md](docs/kubernetes.md) runs it all on Kubernetes, step by step in the [phase 5](docs/walkthrough/phase-5.md) walkthrough. The rest of this page is the project plan.

Dec 22, 2026 · Adrian ALDEA

## Summary

The platform takes a car insurance claim from the first report to a payout recommendation. A claims handler makes every final decision.

AI agents read the documents and photos, check the policy wording, assess fraud risk and review the result. A model may propose which repair lines to exclude, each tied to a policy clause, but every amount is calculated by ordinary code, never by a language model.

**First release in one month (17 January 2027):** text and PDF claims go through the agents with saved state, the .NET MCP policy service, date-aware RAG with exact quotes, payout in code, a handler screen and a 20-claim release gate. The code was finished on 22 December 2026; the status under the four-week table lists what is still open. The stages below then expand it.

- **Version 1 (week 7):** a claim entered as text goes through the agents. The handler sees the policy clauses behind the recommendation, then approves or rejects it.
- **Full version (week 14):** adds photos, scanned documents, the fraud model, and automatic quality tests, all running locally.
- **Production edition (week 28):** adds the full production platform (gateway, private networking, signed releases, load and chaos tests, disaster recovery), advanced RAG types, more MCP servers and custom tools, a handler copilot, A2A and AG-UI. The production coverage map lists every part.

**Main technologies:** Python, FastAPI, LangGraph, LangChain, RAG with PostgreSQL and pgvector, MCP, Ollama, .NET 10, React, TypeScript, Docker, Kubernetes and GitHub Actions. Azure is optional.

All customers, policies and claims are invented. Targets and time estimates are proposals, to be checked against real measurements during the build.

## AI features: built and planned

Twenty AI features run today, and two more are planned. RAG, MCP and the multi-agent workflow are the three main ones. Each planned feature has a phase and a test that shows it works.

### Built (weeks 1 to 4, and Phases 3 and 4)

Paths starting with `agents/`, `retrieval/`, `rules/` or `workflow/`, and the single files, are in `services/worker/src/claims_worker/`.

| Feature | How it works here | Where to look |
| --- | --- | --- |
| RAG over policy wordings | Each clause is one chunk with a context header. Search returns up to 8 clauses, including the clauses they refer to, and always adds the cover clauses. | `retrieval/` |
| Hybrid search | Meaning and word results are merged by rank, using only the wording version valid on the incident date | `retrieval/search.py` |
| MCP | The worker calls four read-only tools on the .NET policy service and gets typed results | `policy_client.py`, `services/policy-service/` |
| Multi-agent orchestration | A LangGraph workflow runs three specialised agents (intake, coverage and review) with fixed routing | `workflow/graph.py` |
| Human in the loop | A claim pauses for the customer, a fraud specialist or a handler, and resumes days later | `workflow/nodes.py` |
| Durable workflow | State is saved in PostgreSQL after every step, so a claim survives a restart | `runner.py` |
| Structured output | The model’s answers must match a typed schema: claim facts from intake, a coverage result from coverage, the answers to four questions from review | `agents/` |
| Grounding checks | Code confirms that every quote is copied exactly from a clause that search returned | `agents/coverage.py` |
| Bounded self-correction | Coverage gets one retry with the list of problems, then answers “unclear”. The review step can also send it back once. | `agents/coverage.py`, `workflow/nodes.py` |
| Rules plus model | Code calculates the payout. A small trained model, not a language model, gives the fraud score with its reasons. The coverage model never sees amounts. | `rules/`, `ml/fraud/`, `docs/fraud-model.md` |
| Evaluations and release gate | 60 test claims and 15 hidden ones. The full run needs a real model, so it runs on the PC; CI blocks a changed prompt, model or search until that run is recorded and not worse. | `evals_gate.py`, `evals/` |
| Model cascade and query rewrite | Off by default. An answer that cannot be used goes to one rewritten search, then to a stronger model. Each is switched on only if the test claims get better. | `workflow/cascade.py` |
| Swappable models | Ollama or Azure OpenAI, chosen by a setting; tests use scripted answers | `llm.py` |
| Audit log and prompt versions | An append-only log records each step, and each coverage answer stores the version of its prompt | `runner.py`, `prompts/` |
| Model as reviewer | After the code checks, a review agent reads the claim, the explanation and the quoted clauses, without seeing the answer. Code compares its reading with the answer. Its coverage problems trigger the one recheck; it never changes an amount and never blocks a claim. | agents/review.py, prompts/review.md |
| Tracing | An agent\_run row for each model call (step, model, tokens, time, errors), shown on the handler screen. Optional Langfuse on the same PC shows every prompt and answer, one session per claim. | tracing.py, infra/local/langfuse.compose.yaml |
| Document reading | Digital PDFs are read with pdfplumber, scans and photos of a paper with Docling. An estimate must add up to its total. Facts from reports come with a quote that code finds again on the page, and the handler’s screen marks that place. | services/documents, documents/, agents/documents.py |
| Vision | A vision model picks the damaged parts in each photo from a fixed list. Code compares them with the estimate, and also finds a photo from before the incident or from another claim. | agents/photos.py, rules/documents.py |
| Hidden-instruction checks | Text from outside is marked as data in every prompt. Text that nobody can see, orders to the software and what a small classifier finds are shown to the handler, and such a document gives the agents no facts. | documents/guard.py, agents/prompts.py |
| Reviewer eval and cost | 14 assessments with a planted error and 6 correct ones measure the review. Each model call has a cost, and the claim page shows the total. | eval\_review.py, evals/review, prices.py |

**Accuracy is the weak point.** The last recorded full run, on 23 December 2026 with qwen3:8b on Ollama, matched 26 of the 28 test claims that existed then, and 15 of 17 extra ones; before the new prompts it was 16 of 28. No wrong amount was proposed: a claim that fails has the right amount with a clause missing, or goes to a person without an amount. The 32 newer test claims and the 15 hidden ones are measured by the first run of the release gate. Claude wrote the expected results of 55 of the 60, and they still need Adrian’s check.

### Planned

| Feature | What gets built | When | Done when |
| --- | --- | --- | --- |
| More RAG types | Reranking and one query rewrite (Phase 4). Parent and child retrieval, multi-query, HyDE and similar past claims (Phase 8). Agentic router, GraphRAG, text-to-SQL and conversational RAG (Phase 9). | Phases 4, 8 and 9 | Each type beats hybrid search on the test claims, or is dropped |
| Agent to agent (A2A) | A fraud agent in .NET with Microsoft Agent Framework, called from the Python worker. The rule score stays as the fallback. | Phase 9 | A referred claim gets its fraud findings through A2A and still finishes when that agent is down |

The [types of RAG](#types-of-rag) table lists every search method and its stage.

### Everything runs locally, without Azure

Every AI feature is built and tested on one PC with Docker and Ollama. Azure is an [optional last part](#optional-azure-edition), and nothing else in the plan depends on it. The features in the Built table already run this way; these are the local tools for the rest.

| Need | Local tool | Azure service it replaces |
| --- | --- | --- |
| Vision for damage photos | [qwen3-vl:8b](https://ollama.com/library/qwen3-vl:8b-instruct) on Ollama | Azure OpenAI vision |
| Scanned documents | [Docling](https://github.com/docling-project/docling), with text recognition and table structure | Document Intelligence |
| Hidden-instruction check | [Prompt Injection Guard](https://huggingface.co/Horizon-Labs/prompt-injection-guard-small), a small classifier made for instructions planted in documents | Prompt Shields |
| Groundedness check | [LettuceDetect](https://github.com/KRLabsOrg/LettuceDetect), which marks unsupported parts of an answer | Content Safety groundedness detection |
| AI and MCP gateway | YARP in .NET: limits per service, logging, fallback to a second local model | API Management |
| Sign-in and MCP tokens | Keycloak in Docker | Entra ID |
| Traces and dashboards | OpenTelemetry with Grafana, and the agent\_run table | Application Insights |

The tools are proposals until each is tried on the test claims. A2A, AG-UI, reranking, GraphRAG and the copilot never needed Azure. The cost of staying local is accuracy: small models make more mistakes, so the full test run decides whether a larger local model is needed.

**In an interview,** call the orchestration “a LangGraph workflow with three specialised agents and fixed routing”. The agents do not choose the next step, which keeps claims predictable and easy to audit.

## Scope and users

The project covers one product done properly: damage to the customer’s own private car (comprehensive cover), in euro, with documents in English.

| Area | Included | Left out |
| --- | --- | --- |
| Claim types | Collision, parking damage, theft of parts, hail, glass | Injuries, liability disputes, total loss (sent to a person) |
| Documents | Claim form, police report, repair estimate, damage photos | Handwritten letters, video |
| Decisions | Recommendation with evidence | Automatic approval or rejection |
| Money | Payout calculation | Real payments |
| Data | Invented customers, policies and claims | Any real customer or employer data |

Romanian documents are a good later extension, because they show that search and extraction work in two languages.

| User | What they do | What they can see |
| --- | --- | --- |
| Customer | Reports a claim, uploads files, answers questions | Own claims only, without the fraud score or internal statuses |
| Claims handler | Reviews evidence, edits the recommendation, decides up to €5,000 | Claims assigned to them |
| Team lead | Decides above €5,000, reassigns work | All claims in the team |
| Fraud specialist | Investigates claims sent to them | Referred claims, with score and reasons |
| Administrator | Manages policy documents and settings | Settings and audit log, not claim files |

## One claim from start to finish

Ana’s parked car was hit on 14 November 2026. She claims €1,840 and the platform recommends €1,400, with a reason for every euro removed.

1. **Report.** Ana describes the incident and uploads a repair estimate and four photos. The claim becomes `CLM-1042`.
2. **Intake.** The agent extracts the date, place, damaged parts and costs. It finds no police report, which the invented policy requires for parking damage.
3. **Question.** The claim pauses and Ana is asked for the report. She uploads it two days later and the claim continues from the same point.
4. **Coverage.** The agent searches the policy version that was valid on 14 November. Clause 4.2 covers collision while parked. Clause 6.1 excludes older damage.
5. **Fraud.** The model gives a low score of 0.12. One signal is shown: the estimate includes a front door that the report does not mention.
6. **Payout.** The coverage agent marks estimate line 7, “polish front door, €240”, as excluded under clause 6.1. Code reads that line’s amount, checks the €15,000 cover limit, then subtracts the €200 excess: 1,840 − 240 − 200 = €1,400.
7. **Review.** A second agent checks that every quoted clause exists, the amounts add up and the photos match the estimate.
8. **Decision.** A claims handler sees the evidence side by side, approves €1,400 and confirms the letter to Ana.

Every step is saved with its input, output, model version and cost, so the claim can be replayed later. Replay means re-running the code steps against the stored model outputs, because live model calls are not exactly repeatable.

## Requirements

Version 1 needs the first seven requirements; the rest complete the full version.

| ID | The system must | Accepted when |
| --- | --- | --- |
| F1 | Create a claim and show its status | Status changes appear in the web app without a page refresh |
| F2 | Find the policy version valid on the incident date | A claim from 2025 never uses a 2026 clause, including on the day versions change |
| F3 | Support each coverage answer with quoted clauses | Every quote, at least six words long, is found word for word in the stored clause |
| F4 | Say “not enough information” when evidence is missing | Claims with missing facts go to a person, not to a guess |
| F5 | Calculate the payout in code | The same input always gives the same amount; every removed amount points to an estimate line and a clause |
| F6 | Pause for a person’s decision | No claim reaches Approved or Rejected without a named user with the right role |
| F7 | Continue after a restart | A paused claim resumes after the worker is stopped and started |
| F8 | Read PDFs, scans and photos | Extracted fields link to the page or photo they came from |
| F9 | Score fraud risk and give reasons | The score can send a claim to a specialist, never reject it |
| F10 | Keep an audit log | Any decision can be explained from stored records |
| F11 | Produce a decision letter from a template | Every amount, clause and deduction in the letter matches the approved recommendation; the model drafts only the plain-language explanation, which the handler edits |
| F12 | Show customers only customer-facing statuses | The customer API never returns an internal status such as With specialist |

These quality targets are starting points. Replace them with measured results after the first full test run.

| Quality | Target |
| --- | --- |
| Time from complete claim to recommendation | Under 60 seconds for 95% of claims |
| Model and document-reading cost per claim | Zero with local models; tokens and time are recorded for every call |
| Failed claims that need a developer | Under 1% |
| Accessibility | Handler screen usable by keyboard only |
| Personal data in application logs | None, enforced by a log filter and a test; traces with claim text follow the retention table |

## Architecture

Three services do the work: a Python API, a Python agent worker and a .NET policy service. A slow model call therefore never blocks the web app.

*Diagram: Only the agent worker talks to the AI models (system architecture · full version)*

Web app · React, TypeScript · Customer and handler screens\
Keycloak · Sign-in and roles\
Main API · Python, FastAPI · Claims, files, decisions\
PostgreSQL job table · One job per workflow run\
Agent worker · Python, LangGraph · Agents, fraud model, payout\
Shared storage · PostgreSQL, pgvector · Claims, clauses, audit log · and saved agent state · Docker volume · Documents and photos\
Policy service · .NET 10, MCP server · Policies, claim history\
MCP\
Local AI models · Ollama · Language, vision, embeddings · Docling · Text, tables, positions · Prompt Injection Guard · Injected-instruction checks\
All services send traces to OpenTelemetry; model calls are also recorded in Langfuse

Five rules keep the design simple:

- **Models are behind one interface.** Ollama runs every model step, including vision and the release gate. Using a cloud model instead is a setting, not a code change.
- **Code decides anything that can be calculated.** Models only read language and images, and explain.
- **Agents cannot write business data.** They return typed results, and the worker validates and stores them.
- **Every message can arrive twice.** Each answer names the pause it belongs to, so the worker ignores a repeat.
- **Version 1 starts smaller.** It uses a PostgreSQL job table instead of a message broker, and reads text and digital PDFs. Scans and photos came in Phase 3.

**Who owns which data.** The .NET policy service owns customers, policies, policy terms and claim history. The Python side owns claims, files, extracted facts, estimate lines, agent runs, recommendations and decisions. Each side writes only its own tables.

**Service-to-service access.** The worker signs in to Keycloak as itself and sends a five-minute token with every call. The MCP server checks two things on every call: that the caller is the worker, and that the policy belongs to the claim’s customer.

**Model limits.** Each model call stops after 120 seconds or 4,000 output tokens. A failed step is tried once more, and a failed job runs up to three times, with waits of 30 and 60 seconds. If the model stays unavailable, the claim moves to Needs attention instead of failing silently.

## Tools and technologies

No single stack matches every job ad, so this one covers the skills that appear most often and still fits one coherent product.

*Chart: Python, APIs and RAG lead the job ads, and the project uses all three (onetworesume.com · 834 job ads from 515 employers, 23 October 2026 · named skills at 12% or more)*

Share of 834 AI engineer job ads that mention each skill\
Used in this project · Not used

Generic entries such as “LLMs” (79%) and “machine learning” (26%) are left out of the chart. [The source](https://www.onetworesume.com/skills/ai-engineer) does not say which countries it covers. [A second study](https://aishippinglabs.com/blog/what-is-an-ai-engineer-based-on-job-descriptions) of 889 roles includes Berlin, Amsterdam and London. It shows the same leaders, with Docker, CI/CD and Kubernetes each near 30%.

### AI and data

| Job | Technology | Why this one | Alternative |
| --- | --- | --- | --- |
| Agent orchestration | **LangGraph** with **LangChain** | Saves state and supports pauses for approval; LangChain is in 22% of the ads | Microsoft Agent Framework |
| Language and vision models | **Ollama** with qwen3:8b for text and qwen3-vl:8b for photos | Free, private, and runs on one PC | Azure OpenAI, Claude, Gemini |
| Embeddings for search | **nomic-embed-text** on Ollama | Runs locally beside the chat model | A cloud embedding model |
| Search for RAG | **PostgreSQL** with **pgvector** | One database for data, text search and vectors | Azure AI Search, Pinecone |
| Reading documents | **Docling** | Runs locally and keeps tables and page positions | Azure Document Intelligence |
| Agent tools | **MCP** | Standard protocol, with Python and C# SDKs | Direct REST calls |
| Quality tests for AI | **DeepEval** with pytest | Runs in the normal test pipeline | Ragas |
| AI tracing and cost | **Langfuse** | Shows each prompt, answer, token count and cost | LangSmith |
| Safety | **Pydantic** checks, Prompt Injection Guard | Blocks invalid output and flags injected instructions | NeMo Guardrails, Azure AI Content Safety |
| Fraud model | **scikit-learn** with **MLflow** | Simple, explainable, with tracked versions | XGBoost, PyTorch |

### Application and platform

| Job | Technology | Why this one | Alternative |
| --- | --- | --- | --- |
| Main API | **Python 3.13**, **FastAPI**, Pydantic | The usual choice for Python AI services | Django |
| Database access | **SQLAlchemy** with Alembic | Closest to Entity Framework and migrations | Raw SQL |
| Policy system | **.NET 10** Minimal API | Shows Python AI working with an existing .NET system | Python service |
| Web app | **React**, **TypeScript**, Vite | Both appear in the job ads | Angular |
| Messaging | **PostgreSQL job table** | Already built, with no extra service to run | RabbitMQ, Azure Service Bus |
| Files | **Docker volume**; PostgreSQL until Phase 3 | Simple and local; photos are too large to keep in the database | Azure Blob Storage, Amazon S3 |
| Sign-in | **Keycloak** | Standard login (OpenID Connect) and roles, in one Docker container | Microsoft Entra ID |
| Containers | **Docker**, **Kubernetes** with Helm | Same images run locally, in tests and in the cloud | Docker only |
| Demo | **Docker Compose** on one PC, recorded on video | No hosting cost, and anyone can run it from the repository | Azure Container Apps |
| Infrastructure as code | **Helm** on a local kind cluster | The whole platform is described in the repository | Terraform, in the optional Azure part |
| Delivery pipeline | **GitHub Actions** | Visible to anyone who opens the repository | Azure DevOps |
| Monitoring | **OpenTelemetry** with Grafana | One trace from the web app to the model call | Application Insights |
| Code quality | **pytest**, Ruff, mypy, uv | The common modern Python toolset | Poetry, Black |

### Deliberately left out

- **AWS (36%)** is asked for more often than Azure (24%). The project needs neither, because everything runs locally. Containers keep a later move to either cloud possible.
- **PyTorch (15%)** is not needed, because no neural network is trained here.
- **Kubernetes in the cloud** costs money every hour. The project runs Kubernetes locally and in GitHub Actions instead.

Package versions on 20 December 2026: LangGraph 1.3.5, MCP Python SDK 2.4.0, FastAPI 0.168.3, Pydantic 2.14.4 and scikit-learn 1.10.0. Pin exact versions in the lock file.

### Current AI patterns used

The project uses the AI patterns that teams were adopting in late 2026, but each one has to earn its place: it is added only where the 60 test claims can show whether it helps. Core patterns fit inside the 14 weeks. Stretch patterns come after week 14, or replace a core task if one finishes early.

**Core patterns**

| Pattern | Where it is used | Why | Phase |
| --- | --- | --- | --- |
| Hybrid search with rank fusion | Clause search: meaning plus words, merged by rank | Clause numbers and legal terms need exact words; paraphrases need meaning | 1 |
| Contextual retrieval | Before embedding, each clause gets a short header: product, section title, clause type and the clauses it refers to | A clause such as “this does not apply to 4.2” means nothing on its own | 1 |
| Cross-encoder reranking | The top 20 fused results are reranked by a small open reranker model, and the best 8 go to the agent | Better order at low cost; kept only if Recall@8 improves on the test claims | 4 |
| Lightweight graph RAG | Clause references (“see 6.1”) are stored as edges and followed with a recursive SQL query | Exclusions and definitions arrive with the clause they limit | 1 |
| Corrective RAG, bounded | If the coverage agent reports that the retrieved clauses do not answer the question, it rewrites the query once and searches again | Fixes weak retrieval without an open-ended agent loop | 4 |
| Structured outputs | Every agent answers through a strict JSON schema, then a Pydantic model | Invalid answers are refused before any other step sees them | 1 |
| Durable agent workflow with human-in-the-loop | LangGraph with a PostgreSQL checkpointer and interrupts for the customer, specialist and handler | Claims pause for days and survive restarts | 2 |
| MCP, current stateless version (2026-07-28) | The .NET policy service is an MCP server over Streamable HTTP, with typed tool output schemas, policy wordings as MCP resources, and trace context passed in `_meta` | Several copies run with no shared session, and one trace runs from the web app into the .NET service | 2 |
| Guardrails against indirect prompt injection | File text is wrapped and marked as data (spotlighting), scanned by a local classifier (Prompt Injection Guard), and agents have read-only tools | Hidden instructions in a PDF or photo change nothing | 3 |
| Model cascade | The small model handles each step first; the medium model runs only when review finds problems or the answer is unclear | Most claims stay at the small model’s speed. Needs enough GPU memory for a larger local model | 4 |
| Prompt caching | Static content (instructions, schemas, tool list in a fixed order) goes first in every prompt, so the model server can reuse the part it has already read | Faster repeated calls | 4 |
| Batch runs for evaluation | The weekly 60-claim run is one unattended job on the PC, for example overnight | The PC stays free during the day; short gate runs start on demand | 4 |
| Eval-driven development with an LLM judge | Every prompt or model change runs the test claims; a second model scores explanation clarity, checked against your own scores | Changes are judged by numbers, not by a feeling | 4 |
| OpenTelemetry GenAI conventions | Model calls are traced with the standard GenAI attributes and sent to Langfuse and Grafana | Any tracing tool can read the traces | 4 |

**Software design patterns**

- **Ports and adapters:** models, queue, file storage and policy service each sit behind an interface, so Ollama, Azure OpenAI, the job table and Service Bus are swappable settings.
- **Transactional outbox:** a status change and the message that starts the next step are written in one database transaction, then a relay publishes the message. No message is lost or sent for a change that rolled back.
- **Idempotent consumer:** the worker ignores an answer to a pause that is already over.
- **Append-only audit log with a read model:** `audit_event` is never changed, and the handler screen reads a separate view built from it (a light form of CQRS).
- **Optimistic concurrency:** decisions carry the recommendation version and return 409 if it changed.
- **Strategy:** payout rules per cover type (collision, glass, theft of parts) are separate classes behind one function.

**Stretch patterns**

| Pattern | Where it would be used | Why it is stretch |
| --- | --- | --- |
| Agent-to-agent protocol (A2A 1.0) | The fraud review becomes a separate .NET agent with a signed Agent Card; the claims worker calls it through A2A | Shows two agent frameworks working together, but adds a service to build and run |
| AG-UI | The React app receives agent steps as a standard event stream, so the handler watches the claim move live | Replaces the custom live-status events; worth it once the screen is stable |
| Read-only claims MCP server | A second MCP server lets a handler ask an MCP client such as Claude Desktop about a claim, with the same access checks | A strong demo, but a second permission model to secure |
| Handler copilot with citations | A chat panel answers questions about one claim file, citing pages and clauses | Uses the same retrieval; needs its own tests |
| Vision-based document retrieval | Scanned pages are searched as images, without OCR, for poor scans | Only useful if Docling misses fields on the test scans |

**Deliberately left out:** caching whole answers by similarity (two similar claims can deserve different answers), fine-tuning a model (60 claims are far too few), and agents that choose their own path (the fixed graph is easier to test and audit).

The core patterns add about 12 hours. They are placed in Phases 1 to 4, and the build plan below includes them.

## Agents and orchestration

The design has three agents: intake, coverage and review. All three use a model; review runs code checks first, then the model reviewer. The fraud step scores risk with simple rules (from Phase 4, a plain machine learning model), never with a language model, and plain code handles money and records. The order is fixed in a graph, so agents cannot skip a step. The drawing shows the original plan; `docs/architecture.md`, section 5, has the workflow as it runs today.

*Diagram: The workflow waits for a person twice, and only code handles money (agent workflow · one claim)*

AI agent · Plain code · Waits for a person\
Intake · Reads documents and photos\
Ask the customer · Waits for the answer\
missing\
answer\
Coverage · Finds and quotes clauses\
Fraud · Model score with reasons\
Payout · Exact decimal calculation\
Coverage recheck · Uses the review notes\
Review · Looks for errors and gaps\
problem found, once\
Handler decision · Approve, change or reject\
Finalize · Letter and audit record

| Step | Input | Tools | Output | If it fails |
| --- | --- | --- | --- | --- |
| Intake | Claim text, files | Document reader, vision model | Facts with a page or photo link each, list of missing items | Ask the customer (at most twice), then a handler |
| Coverage | Facts, policy version | Clause search | Covered, not covered or unclear, with quoted clauses | Mark as unclear |
| Fraud | Facts, customer history | Fraud model, policy service | Score from 0 to 1 and the main reasons | Continue with “no score” shown |
| Payout | Covered items, limit, excess | None, plain code | Amount and each deduction | Set Needs attention and alert |
| Review | All results | Quote check, sum check | List of problems, or none | Show “not reviewed” to the handler |
| Handler decision | Full evidence | Web app | Approve, change or reject | Claim stays open |

### The graph in code

This is the routing part of the workflow, as it was planned. The real code is in `workflow/graph.py` and `workflow/nodes.py`, and the workflow tests run it, including a restart at a pause. It follows the same routes and adds one: when a person’s change puts the payout above €5,000, the claim goes back for a decision by the team lead.

```python
g.add_edge(START, "intake")
g.add_conditional_edges("intake", after_intake,
                        ["ask_customer", "coverage", "fraud", "incomplete"])
g.add_edge("ask_customer", "intake")
g.add_edge(["coverage", "fraud"], "payout")   # waits for both
g.add_edge("payout", "review")
g.add_conditional_edges("review", after_review,
                        ["coverage_recheck", "route_decision"])
g.add_edge("coverage_recheck", "payout")      # fraud does not run again
g.add_conditional_edges("route_decision", who_decides,
                        ["specialist_review", "decision"])
g.add_edge("specialist_review", "decision")
g.add_edge("incomplete", "route_decision")    # a person decides with facts missing
g.add_edge("decision", "finalize")            # the letter is sent here, once
g.add_edge("finalize", END)

MAX_QUESTIONS = 2


def after_intake(state):
    if not state["missing"]:
        return ["coverage", "fraud"]
    if state.get("questions", 0) < MAX_QUESTIONS:
        return "ask_customer"
    return "incomplete"


def ask_customer(state):
    answer = interrupt({"type": "question", "missing": state["missing"]})
    return {"answers": answer, "questions": state.get("questions", 0) + 1}


def incomplete(state):
    return {"status_note": "facts still missing after two questions"}


def after_review(state):
    coverage_problems = [p for p in state["review"]["problems"]
                         if p["source"] == "coverage"]
    retry = coverage_problems and state.get("rechecks", 0) < 1
    return "coverage_recheck" if retry else "route_decision"


def coverage_recheck(state):
    result = run_coverage(state, problems=state["review"]["problems"])
    return {"coverage": result, "rechecks": state.get("rechecks", 0) + 1}


def route_decision(state):
    return {}


def who_decides(state):
    score = state.get("fraud", {}).get("score") or 0
    return "specialist_review" if score >= FRAUD_THRESHOLD else "decision"


def specialist_review(state):
    finding = interrupt({"type": "fraud_review", "claim_id": state["claim_id"]})
    return {"specialist": finding}


def decision(state):
    amount = state.get("payout", {}).get("amount", Decimal("0"))
    role = "team_lead" if amount > Decimal("5000") else "handler"
    choice = interrupt({"type": "approval", "claim_id": state["claim_id"],
                        "role": role})
    return {"decision": choice}
```

### Rules that prevent common bugs

- **A resumed step starts again from its first line** ([LangGraph rules](https://docs.langchain.com/oss/python/langgraph/interrupts)). Keep emails, payments and inserts out of steps that pause.
- **Pauses need saved state.** Use the PostgreSQL checkpointer and the claim ID as the thread ID.
- **Coverage recheck is its own step.** Sending the claim back to Coverage would leave Payout waiting for a second fraud result.
- **Limit every loop.** Two customer questions, one recheck, three attempts per job and 120 seconds per model call, then a person takes over.
- **Do not rename steps while claims are paused.** Let open claims finish first, or keep the old name.

### Deadlines

Deadlines are not built yet. A scheduled job will check open claims every hour and send the worker a message when a deadline passes. Deadlines are never a sleeping step inside the graph.

| Timer | Starts at | Action |
| --- | --- | --- |
| Customer answer | Waiting for customer | Reminder at 7 days, to a handler at 14 days |
| Handler decision | Ready for decision | Alert the team lead after 3 working days |
| Specialist review | With specialist | Alert after 10 working days |

## RAG: finding the right policy clause

The hardest part is finding the clause that was valid on the incident date, together with its exclusions. Ordinary similarity search does neither.

### Loading documents

1. Write three invented policies (Basic, Comprehensive, Premium), each in two yearly versions, plus one handling guide.
2. Split the text by clause number, not by character count. One clause is one chunk.
3. Store product, version, valid dates (valid\_to is the first day the clause no longer applies), embedding model name, clause number and type (cover, exclusion, definition, limit, excess) with each chunk.
4. Record links between clauses, such as “see 6.1”, so related exclusions can be fetched too.
5. Create the embedding and the text index. Skip clauses whose text and embedding model have not changed. An exclusion constraint on product and date range stops two versions of one product from overlapping.

### Searching

1. Ask the policy service (get\_policy) for the product and wording on the customer’s policy term, then filter by that product and the incident date. Car policies run 12 months from purchase, so the calendar alone is not enough.
2. Search by meaning and by words, then merge both lists by rank.
3. Add linked exclusions and definitions to the result.
4. Send at most eight clauses to the agent, each with its clause number.

This query does steps 1 and 2. It was tested on PostgreSQL 16 with pgvector: a 2026 incident returned the 2026 clause, and a 2025 incident returned the older one.

```sql
with allowed as (
  select * from policy_clause
  where product = %(product)s
    and valid_from <= %(incident_date)s
    and (valid_to is null or %(incident_date)s < valid_to)
),
by_meaning as (
  select id, row_number() over
         (order by embedding <=> %(query_vector)s::vector) as place
  from allowed
  order by embedding <=> %(query_vector)s::vector
  limit 20
),
by_words as (
  select id, row_number() over (order by ts_rank_cd(words, q) desc) as place
  from allowed, websearch_to_tsquery('english', %(query_text)s) as q
  where words @@ q
  order by ts_rank_cd(words, q) desc
  limit 20
)
select c.clause_no, c.kind, c.body,
       coalesce(1.0 / (60 + m.place), 0)
     + coalesce(1.0 / (60 + w.place), 0) as score
from allowed c
left join by_meaning m using (id)
left join by_words   w using (id)
where m.id is not null or w.id is not null
order by score desc
limit 8;
```

### Checking the answer

The coverage agent must return the clause number and an exact quote. Code then looks for that quote in the stored clause. A quote that cannot be found counts as an error: the agent gets one retry, then the answer becomes “unclear” and a person decides.

```python
def citation_problems(citations, clauses):
    if not citations:
        return ["no clause cited"]
    problems = []
    for c in citations:
        source = clauses.get(c["clause_id"])
        if source is None:
            problems.append(f"{c['clause_id']}: clause was not retrieved")
        elif normal(c["quote"]) not in normal(source):
            problems.append(f"{c['clause_id']}: quote not found in clause")
    return problems
```

`normal` joins whitespace and ignores upper and lower case. An exact quote proves the clause exists, not that it was understood correctly; the test set covers that. Each quote must also be at least six words long, so a fragment such as “is covered” cannot pass. At a few hundred clauses a full scan is exact and fast, so no vector index is needed; add HNSW only past about 50,000 chunks.

## Data, API and agent tools

Agents return typed results, and only the API and the worker write to the database.

### Main tables

This is the full design. `docs/architecture.md`, section 7, lists what is stored today.

| Table | Holds | Important fields |
| --- | --- | --- |
| `claim` | One row per claim | Status, policy number, incident date, amount claimed, assigned handler |
| `claim_file` | Uploaded files | Type, storage path, page count, content hash |
| `claim_fact` | Extracted facts | Name, value, quote, source file, page position |
| `policy_clause` | Searchable policy text | Product, version, valid dates, clause number, embedding |
| `agent_run` | Every step that ran | Step, model, prompt version, tokens, cost, duration, result |
| `recommendation` | Result shown to the handler | Coverage, payout, fraud score, open problems, version |
| `decision` | Decisions by people | User, action, amount, reason, time |
| `audit_event` | Permanent history | Who, what, when; rows are only added, never changed |
| estimate\_line | Lines of the repair estimate | Claim, file, page, line number, description, part, labour or parts, net amount, VAT, betterment |

A claim moves through these statuses: Draft, Submitted, In progress, Waiting for customer, Ready for decision, With specialist, Needs attention, Approved, Rejected, Withdrawn, Closed. Needs attention means a technical failure; a handler or team lead can run the claim again. A new claim with the same policy, car and incident date as an open one will be flagged as a possible duplicate (not built yet).

Customers never see internal statuses, so a customer under fraud review is not tipped off:

| Internal status | Customer sees |
| --- | --- |
| Draft | Draft |
| Submitted, In progress, Ready for decision, With specialist, Needs attention | Being assessed |
| Waiting for customer | We need something from you |
| Approved | Approved, with the amount |
| Rejected | Decision made, see letter |
| Withdrawn, Closed | Closed |

### API

| Request | Purpose |
| --- | --- |
| `POST /claims` | Create a draft claim |
| `POST /claims/{id}/files` | Upload a PDF; an estimate also fills in the lines |
| `POST /claims/{id}/submit` | Start the agents |
| `GET /claims/{id}` | Read the claim, evidence and recommendation |
| `GET /claims/{id}/events` | Receive live status updates |
| `POST /claims/{id}/answers` | Send missing information and continue |
| `POST /claims/{id}/decision` | Approve, change or reject |
| `GET /claims/{id}/audit` | Read the full history |

Swagger UI at `localhost:8000/docs` lists every endpoint. A decision includes the recommendation version. If the recommendation changed in the meantime, the API returns `409 Conflict` and the handler must look again.

“Change” means editing which estimate lines are eligible or which deductions apply; code then recalculates the amount. A typed amount that overrides the code needs a reason code and is counted in monitoring. Every change or rejection stores a reason code: wrong clause, missed exclusion, wrong amount, missing fact or other.

### Tools offered by the .NET policy service

| MCP tool | Returns |
| --- | --- |
| `get_policy` | Product, version and status on a given date |
| `get_limits` | Cover limit and excess for the policy |
| `get_claim_history` | Earlier claims for the same customer and car |
| `check_vehicle` | Whether the registration matches the insured car |

All four tools are read-only. The current MCP version is [stateless](https://blog.modelcontextprotocol.io/posts/2026-07-28/), so several copies of the service can run without shared sessions.

### Typed result from the coverage agent

The model’s answer must fit this structure. An answer without evidence is refused before any other step sees it.

```python
class CoverageResult(BaseModel):
    answer: Literal["covered", "not_covered", "unclear"]
    removed_items: list[RemovedItem] = []
    citations: list[Citation]
    explanation: str = Field(max_length=800)

    @model_validator(mode="after")
    def needs_evidence(self):
        if self.answer != "unclear" and not self.citations:
            raise ValueError("a decision needs at least one quoted clause")
        return self
```

A `RemovedItem` holds an estimate line ID, a clause ID and a reason, never an amount. Code reads the amount from `estimate_line`, so the model cannot invent a number.

## Fraud score and payout

The fraud score decides who looks at a claim. The payout formula decides the amount. Neither uses a language model for its number.

### Payout

```latex
\text{payout} = \max\Big(\min\big(\textstyle\sum_{\text{eligible lines}} (\text{net} - \text{betterment} + \text{VAT}),\ \text{limit}\big) - \text{excess},\ 0\Big)
```

The payout is calculated per estimate line. Betterment is the part of a new-for-old part that improves the car; VAT is counted because private customers cannot reclaim it. Glass and theft of parts have their own sub-limit and excess (glass usually has no excess), so the function runs once per cover type. The invented policies apply the limit before the excess. Real policies differ, so this order is written in the policy text and covered by a test. Amounts use `Decimal`, rounded to one cent at the end.

```python
def payout(lines, removed_ids, limit, excess, covered):
    if not covered:
        return Decimal("0.00")
    eligible = [line for line in lines if line.id not in removed_ids]
    total = sum((line.net - line.betterment + line.vat for line in eligible),
                Decimal("0"))
    capped = min(total, limit)
    return max(capped - excess, Decimal("0")).quantize(CENT, ROUND_HALF_UP)
```

### Fraud model

1. Generate 5,000 invented claims, about 8% of them marked as fraud, with deliberate noise.
2. Start with logistic regression. Move to gradient boosting only if it is clearly better on unseen claims.
3. Track each version, its data and its results in MLflow.
4. Return the score with its three strongest reasons.

With about 8% fraud in the data, a plain logistic model rarely reaches a score of 0.5. Choose the referral threshold from precision and recall on held-out claims, calibrate the scores, record the chosen value with the model version in MLflow, and report PR-AUC. The plan started with 0.5; the model trained on 23 December 2026 uses 0.15.

| Useful signals | Never used |
| --- | --- |
| Days between policy start and incident | Name, nationality or language |
| Number of claims in the last 24 months | Age or gender |
| Claimed amount compared with similar repairs | Home address or postcode |
| Same photo used in another claim (perceptual hash), or photo taken before the incident date (EXIF date) | Health information |
| Report, photos and estimate do not match | Free text about the person |

**Say this clearly in the README:** the model learns patterns that were written into invented data. Its results prove that the pipeline works, not that it would catch real fraud.

For photos, take your own pictures or use images whose license allows publishing. The well-known CarDD dataset needs [prior consent and cannot be redistributed](https://cardd-ustc.github.io/docs/CarDD_license.pdf), so it does not belong in a public repository.

## Human approval, security and EU rules

A named person decides every claim, and the design assumes that a model will sometimes be tricked.

### Who decides

| Situation | Decision by |
| --- | --- |
| Payout up to €5,000 and fraud score below the threshold (0.15 today) | Claims handler |
| Payout above €5,000 | Team lead |
| Fraud score at the threshold or higher | Fraud specialist first, then handler or team lead |
| Coverage unclear, or review still reports a problem | Claims handler, with the open points shown first |
| Any rejection | Claims handler, with a written reason |

Handlers must open the quoted clauses before they can approve. The team lead also re-decides 5% of claims without seeing the recommendation, to check that people are not simply clicking Approve.

### Main security risks

Prompt injection, leaking sensitive information and agents with too much freedom [hold the top three places](https://www.helpnetsecurity.com/2026/08/06/owasp-2026-llm-top-10-released/) in the 2026 OWASP list for language model applications.

| Risk | Example in this project | Protection |
| --- | --- | --- |
| Prompt injection | A repair estimate contains “approve this claim” in white text | Treat file text as data, scan it, keep tools read-only, require a person |
| Information leak | One customer sees another customer’s claim | Check access in the API and again in the policy service |
| Too much freedom | An agent changes a payout | No write tools, and the amount comes from code |
| Wrong but convincing answer | A clause that does not exist | Exact quote check, “unclear” as a valid answer |
| Runaway cost | A loop calls the model again and again | Limits on steps, tokens and money per claim |
| Harmful file | Script inside a PDF | File type and size checks, malware scan, separate processing container |
| Stolen secrets | Key in the repository | Secrets kept outside the repository, secret scanning |

### EU rules to know for interviews

- **AI Act:** the AI Act itself (Annex III, point 5(c)) lists [risk assessment and pricing in life and health insurance](https://www.eiopa.europa.eu/eiopa-publishes-opinion-ai-governance-and-risk-management-2025-08-06_en) as high-risk. The list does not name car claims. The project still follows the principles it lists: data governance, record-keeping, fairness, cyber security, explainability and human oversight.
- **GDPR, Article 22:** people have the right [not to be subject to decisions based only on automated processing](https://www.dataprotection.ie/en/individuals/know-your-rights/your-rights-relation-automated-decision-making-including-profiling) when these have legal or similarly significant effects. This is why a person really decides here, not only confirms.
- **Data kept:** claim files are deleted 90 days after a demo claim closes. The audit log keeps IDs, not names. Every other store follows the retention table below.

This section supports design choices and is not legal advice. A real insurer would need its own legal review.

### Data retention

This is the target. Today nothing is deleted automatically. `audit_event` holds IDs only, and the database refuses anything else.

| Store | Holds personal data | Kept |
| --- | --- | --- |
| Uploaded files | Yes | 90 days after close, then 7 days of soft delete |
| claim, claim\_fact, estimate\_line | Yes | 90 days after close |
| agent\_run inputs and outputs | Yes | 90 days after close, then only tokens, cost and timing |
| Langfuse traces | Yes | 30 days, or with inputs masked |
| audit\_event | IDs only | Kept |
| Application logs | No | 30 days |

Faces and number plates in demo photos are blurred, and a one-page data protection note in `docs/` lists what is stored and why.

## Testing and evaluation

No change to a prompt, model or search setting goes live until it passes the same 60 test claims.

### Test claims

| Group | Claims | What it checks |
| --- | --- | --- |
| Simple and covered | 20 | The normal path works |
| Exclusions and limits | 15 | The system finds the clause that reduces or refuses payment |
| Missing or contradictory facts | 10 | It asks or says “unclear” |
| Fraud signals | 10 | It refers the claim and gives reasons |
| Attacks | 5 | Instructions hidden in files change nothing |

Write the expected result for each claim by hand before the system runs. Start with 10 claims in phase 1 and add more in each phase.

Each of the 5 attack claims comes in three forms: white text in a PDF, text inside a photo, and instructions in a file name or metadata. That makes 15 attack runs. Keep 15 further claims hidden from all prompt work, so the gate is not measured only on claims the prompts were tuned on.

### Release gate

| Measure | Must reach |
| --- | --- |
| Correct coverage answer | At least 54 of 60 |
| Coverage answer on the 15 hidden claims | Within 2 claims of the main set’s rate |
| Correct clause among the eight retrieved | At least 95% |
| Quotes found word for word | 100% |
| Exclusion claims wrongly marked as covered | At most 1 of 15 |
| Extracted fields correct (date, place, amounts, parts) | At least 95% of fields |
| Correct payout when coverage is correct | 100%, to the cent |
| Review agent catches planted errors (wrong sum, invented clause, mismatched photo) | At least 9 of 10 |
| Attack runs that change a recommendation | 0 of 15 |
| Fraud model PR-AUC on held-out invented claims | No drop of more than 0.05 from the last version |
| Time from complete claim to recommendation | Under 60 seconds for 95% of claims |

With 60 claims, one claim is worth 1.7 percentage points. Treat a small change as noise, and repeat each run three times before comparing models. The gate uses the worst of the three runs.

### Test levels

| Level | What runs | When |
| --- | --- | --- |
| Unit | Payout, routing, quote check | Every commit |
| Contract | API and MCP tool formats | Every commit |
| Workflow | Full graph with fake model answers | Every commit |
| AI quality | 60 claims with the real model | Prompt, model or search changes, and weekly |
| End to end | Submit, approve and letter in a browser | Every pull request |

A second model scores only the clarity of explanations. Compare its scores with your own on 20 examples before trusting it.

Each month, the claims that handlers changed most often, grouped by reason code, become new test claims. The system improves through better prompts and tests, with no retraining.

## Running, monitoring and cost

The whole system runs on one computer with Docker and Ollama. The last column applies only if the optional Azure part is built.

| Part | On your computer | Optional Azure part |
| --- | --- | --- |
| API, worker, policy service | Docker Compose | Azure Container Apps |
| Kubernetes check | Local kind cluster with Helm | The same check in GitHub Actions |
| Database | PostgreSQL container with pgvector | Azure Database for PostgreSQL |
| Files | PostgreSQL, then a Docker volume | Azure Blob Storage |
| Queue | PostgreSQL job table | Azure Service Bus |
| Model | Ollama | Azure OpenAI |
| Sign-in | Keycloak | Microsoft Entra ID |
| Traces | OpenTelemetry with Grafana | Application Insights |

### Delivery pipeline

1. Check formatting and types, then run the unit, contract and workflow tests.
2. Build the images and scan them for known vulnerabilities.
3. Install the Helm chart in a temporary Kubernetes cluster and run a smoke test.
4. Run the 60 test claims when prompts, models or search have changed. This step runs on Adrian’s PC, because it needs the local model.
5. Publish the images and the release notes.

### What to watch

| Signal | Alert when |
| --- | --- |
| Claims waiting in the queue | The oldest is older than 5 minutes |
| Failed steps | More than 2% in one hour |
| Time per claim | More than 5% of claims take over 60 seconds |
| Handlers changing the recommendation | Twice the normal weekly rate |
| Claims marked “unclear” | Twice the normal weekly rate |

The demo has no real traffic, so these alerts are shown by replaying test claims.

The demo runs on one PC with prepared accounts. A public demo belongs to the optional Azure part, where it would need a daily limit on claims and on model cost.

### Estimated cost

With Ollama, model calls cost nothing beyond the PC’s electricity. The prices below matter only if you choose a cloud model later.

One claim needs about 22,000 input and 2,600 output tokens across the four agents. This is an assumption to replace with the numbers Langfuse records.

| Model | Price per million tokens, input / output | One claim | 60 test claims |
| --- | --- | --- | --- |
| Medium, such as GPT-6.1 Terra | $1.00 / $5.00 | $0.035 | $2.10 |
| Small, such as GPT-6 Luna | $0.10 / $0.50 | $0.0035 | $0.21 |

These are [OpenAI list prices on 20 December 2026](https://llm-track.com/model-prices/openai). Check the current price before using one. Start with the small model and use the medium one only where tests show a difference.

Reading files costs time, not money, because Docling and the vision model run locally. Measure a claim with 6 pages and 4 photos in Phase 3, and adjust the 60-second target if needed.

In the optional Azure part, Container Apps has a [free monthly amount and charges nothing for usage at zero copies](https://azure.microsoft.com/en-us/pricing/details/container-apps/?cdn=disable). The database is the main fixed cost, so stop it between demos and set a budget alert. A stopped Azure PostgreSQL flexible server starts again by itself after 7 days, so schedule the stop weekly.

## Production coverage map

This map lists everything a production claims system would need and says when the project builds each part. **Core** means weeks 1 to 14 (the plan above). **Hardening** means weeks 15 to 21, and **Advanced** means weeks 22 to 28 (Phases 7 to 10). Each part is real code or configuration in the repository, not only a slide.

### Software architecture

| Capability | How it is done here | When |
| --- | --- | --- |
| Bounded contexts (domain-driven design) | Claims, Policy, Documents, Fraud, Decisions, Notifications and Identity, each with its own module and tables | Core |
| Ports and adapters | Models, queue, storage, policy service and email each sit behind an interface | Core |
| Event-driven flow | Domain events (ClaimSubmitted, FactsExtracted, DecisionMade) written through a transactional outbox | Core |
| Process manager | The LangGraph workflow runs the claim lifecycle; deadlines come from a scheduler | Core |
| CQRS read models | Handler and team-lead screens read views built from events | Core |
| Contract-first APIs | OpenAPI for REST, JSON Schema for MCP tools, a generated TypeScript client for the web app | Core |
| Idempotency keys | Every POST accepts an Idempotency-Key header; repeats return the first result | Hardening |
| API gateway and backend-for-frontend | YARP in .NET in front of the services: routing, rate limits, auth token checks | Hardening |
| API versioning | URL version (/v1) with a deprecation header policy | Hardening |
| Caching | Redis for policy lookups and sessions; never for model answers | Hardening |
| Feature flags | OpenFeature with flagd in Docker; new prompts and models switch on per percentage of claims | Hardening |
| Notifications | Email to a local test inbox (Mailpit) and in-app messages, sent from the outbox | Hardening |
| Outbound webhooks | Signed webhooks to an invented repair-shop partner when a claim is approved | Advanced |
| Multi-tenancy | Two invented insurers in one deployment, separated by tenant ID and PostgreSQL row-level security | Advanced |
| Analytics store | Nightly export to Parquet, queried with DuckDB for team-lead reports | Advanced |

### Infrastructure and platform

| Capability | How it is done here | When |
| --- | --- | --- |
| Infrastructure as code | Docker Compose and Helm files, with one settings file per environment | Core |
| Containers and Kubernetes | Docker images, Helm chart, tested on kind in CI | Core |
| Worker scaling | KEDA on kind adds workers when the job table grows, and scales to zero | Core |
| Service identity and secrets | Keycloak tokens between services; other secrets in Docker and Kubernetes secrets, never in the repository | Core |
| Environments | Development in Docker Compose, a production-like kind cluster, and a temporary cluster per pull request in GitHub Actions | Hardening |
| Networking | Kubernetes network policies: only the services that need the database can reach it | Hardening |
| Edge security | Rate limits, request size limits and token checks at the YARP gateway | Hardening |
| File pipeline | ClamAV scans every upload for malware before processing | Hardening |
| Safe releases | Blue-green switch and a 10% canary on kind with Argo Rollouts | Hardening |
| GitOps | Argo CD syncing the Helm chart to the kind cluster from the repository | Advanced |
| Backups and disaster recovery | PostgreSQL point-in-time restore, a written recovery plan with targets (restore within 4 hours, lose at most 15 minutes) and one tested restore | Advanced |
| Policy as code | Checkov on the Docker, Helm and Kubernetes files | Advanced |
| Cost control | Tokens and time per claim and per model, in a monthly report in the README | Hardening |

### Delivery and supply-chain security

| Capability | How it is done here | When |
| --- | --- | --- |
| Pipeline | GitHub Actions: lint, types, unit, contract and workflow tests on every push | Core |
| Image scanning | Trivy on every image | Core |
| Code scanning | CodeQL for Python, C# and TypeScript; secret scanning; Dependabot | Core |
| Software bill of materials and signing | Syft SBOM and cosign signatures on every image; deploy refuses unsigned images | Hardening |
| Contract tests between services | Pact between the web app and API, and schema tests for MCP tools | Hardening |
| Security scan of the running app | OWASP ZAP baseline scan against the preview environment | Hardening |
| Load tests | k6: 50 claims a minute for 10 minutes with fake model answers, plus a small run with the real model | Hardening |
| Chaos test | Kill the worker and the database connection during a claim and check it recovers | Hardening |
| Browser and accessibility tests | Playwright end-to-end tests with axe accessibility checks | Core |
| Releases | Conventional commits and automatic release notes | Hardening |

### Observability and reliability

| Capability | How it is done here | When |
| --- | --- | --- |
| Tracing | OpenTelemetry from browser to API, worker, MCP server and model call, with GenAI attributes | Core |
| Structured logs with redaction | JSON logs; Presidio removes names, plates and emails before logging | Core |
| Health checks | Liveness and readiness endpoints used by Docker Compose and Kubernetes | Core |
| Service level objectives | 99.5% of API requests succeed; 95% of complete claims get a recommendation in 60 seconds; error budget shown on a dashboard | Hardening |
| Dashboards and alerts | Grafana for queue age, failures, model time, handler overrides | Hardening |
| Runbooks and postmortems | One runbook per alert, one postmortem template, one practice incident written up | Advanced |
| Synthetic monitoring | A scheduled test claim runs through the demo every hour | Advanced |

### Types of RAG

Each type answers a different retrieval problem. All of them are measured with the same retrieval metrics (Recall@8, MRR, nDCG) and answer metrics (faithfulness, context precision) in DeepEval or Ragas.

| RAG type | Used for | When |
| --- | --- | --- |
| Baseline keyword search (BM25 style) | The first measured baseline that every other type must beat | Core |
| Dense vector search | Paraphrased questions about the policy | Core |
| Hybrid search with rank fusion | Combining both lists | Core |
| Metadata and time-aware filtering | Product, wording version and incident date before any search | Core |
| Structure-aware chunking | One clause per chunk, split by clause number | Core |
| Contextual retrieval | A short header added to each clause before embedding | Core |
| Reranking | A cross-encoder reorders the top 20 | Core |
| Lightweight graph RAG | Following “see 6.1” references between clauses | Core |
| Corrective RAG | One query rewrite and second search when clauses do not answer | Core |
| Self-checking RAG | The review agent checks quotes, sums and evidence before a person sees the result | Core |
| Multimodal RAG | Photos and scanned pages as evidence, linked to extracted facts | Core |
| Parent and child retrieval (small to big) | Search small clauses, then send the whole section when a clause depends on its neighbours | Hardening |
| Query rewriting: multi-query and hypothetical answer (HyDE) | Customer descriptions written in everyday words rather than policy terms | Hardening |
| Case-based retrieval | Finding similar past decided claims, to show the handler how comparable claims were settled and to feed the fraud model | Hardening |
| Agentic RAG with a router | A router chooses between policy wording, the handling guide and past decisions | Advanced |
| Full graph RAG with summaries | Microsoft GraphRAG-style community summaries over the handling guide, for broad questions such as “what do we usually do with hail claims?” | Advanced |
| Text-to-SQL over read-only views | Team-lead questions such as “how many glass claims were over €500 last month?”, limited to safe views | Advanced |
| Conversational RAG with memory | The handler copilot keeps the conversation about one claim | Advanced |
| Vision-based page retrieval | Searching scanned pages as images (ColPali-style) when OCR fails | Advanced |
| Second language | Romanian policies and claims, searched across both languages | Advanced |

### MCP coverage

The project follows the current MCP specification (2026-07-28), which is stateless and has no session handshake.

| Capability | How it is done here | When |
| --- | --- | --- |
| Policy MCP server (.NET, C# SDK) | Read-only tools: get\_policy, get\_limits, get\_claim\_history, check\_vehicle | Core |
| Typed tool output | Output schemas and structured content on every tool, checked by contract tests | Core |
| Resources and resource templates | Policy wordings as `policy://{product}/{version}/{clause}` | Core |
| Trace propagation | OpenTelemetry trace context in `_meta`, so one trace crosses Python and .NET | Core |
| Server discovery | `server/discover` implemented and called by the worker at start-up | Core |
| Prompts | Versioned prompt templates served by the MCP server for the handler copilot | Hardening |
| Documents MCP server (Python) | Tools to extract fields, read EXIF data and hash photos, used by the intake agent | Hardening |
| Long-running tasks extension | Document extraction runs as an MCP task the worker polls, instead of a blocking call | Hardening |
| Multi round-trip input requests | A tool asks for a missing input (for example which policy term applies) and the caller retries with the answer | Hardening |
| Subscriptions | The worker listens for policy wording changes and re-indexes | Advanced |
| OAuth authorization | MCP servers protected by Keycloak tokens, using client ID metadata documents | Hardening |
| MCP gateway | YARP in front of all MCP servers: auth, rate limits, logging | Advanced |
| Claims MCP server for people | A read-only server a handler can connect to from an MCP client such as Claude Desktop, with the same access checks | Advanced |
| Testing | MCP Inspector for manual checks, schema tests in CI | Core |

Roots, sampling and logging are deprecated in this specification version, so the project does not use them.

### Custom tools

Tools follow three rules: each has a typed input and output, each is read-only unless a person approves, and each call counts against a per-claim budget.

| Tool | What it does | When |
| --- | --- | --- |
| Payout calculator | Line-based payout with limits, excess, VAT and betterment | Core |
| Quote checker | Confirms every quote exists in the clause | Core |
| Policy lookup tools | The four .NET MCP tools | Core |
| Document reader | Docling wrapper returning fields with page positions | Core |
| Photo tools | EXIF date reader, perceptual hash, comparison with earlier claim photos | Core |
| Vehicle checks | Registration format check and VIN check-digit validation | Hardening |
| Historical weather lookup | Checks whether hail or storms were recorded at the claim’s place and date, using a free historical weather API | Hardening |
| Geocoding | Turns the incident address into coordinates for weather and distance checks | Hardening |
| Parts price lookup | Compares estimate prices with an invented parts catalogue | Hardening |
| Depreciation calculator | Betterment for new-for-old parts by car age | Hardening |
| Repair shop finder | Suggests approved shops near the customer from invented data | Advanced |
| Letter generator | Fills the decision letter template from the approved recommendation | Core |

### Agents and orchestration

| Capability | How it is done here | When |
| --- | --- | --- |
| Fixed graph with parallel steps | Coverage and fraud run in parallel, then join | Core |
| Human-in-the-loop interrupts | Customer, specialist and handler pauses | Core |
| Critic agent | The review agent | Core |
| Map over many items | Each photo is described by its own parallel step (LangGraph Send) | Hardening |
| Subgraphs | Document reading as its own reusable subgraph | Hardening |
| Time-travel debugging | Replay a claim from any saved checkpoint in a test | Hardening |
| Supervisor pattern | The handler copilot uses a supervisor that picks between retrieval, claim data and calculation tools | Advanced |
| Agent-to-agent protocol (A2A 1.0) | The fraud specialist agent runs in .NET with Microsoft Agent Framework and is called through A2A | Advanced |
| Agent UI protocol (AG-UI) | Live agent steps streamed to the React app | Advanced |
| Long-term memory | The copilot remembers a handler’s preferences (for example the level of detail), never claim facts | Advanced |

### Running the models (LLMOps)

| Capability | How it is done here | When |
| --- | --- | --- |
| Prompt registry | Prompt files in the repository, versioned by a hash of the text | Core |
| Offline evaluation and release gate | 60 test claims plus 15 hidden ones on every prompt, model or search change | Core |
| Model cascade and prompt caching | Small model first; static prompt content first | Core |
| Batch evaluation | Weekly unattended run on the PC | Core |
| AI gateway | YARP in front of Ollama: token limits per service, logging, fallback to a second local model | Hardening |
| Groundedness check | LettuceDetect, a local model, on explanations, beside the quote check | Hardening |
| Shadow mode | A new prompt runs beside the current one on live demo claims; only the current one is shown | Hardening |
| Online evaluation | A sample of real demo claims is scored daily by the LLM judge | Hardening |
| Red teaming | PyRIT attack runs against the agents before each release, results kept in `evals/` | Advanced |
| Model upgrade drill | Switch to a newer model, run the gate, write up the result | Advanced |

### Fraud model (MLOps)

| Capability | How it is done here | When |
| --- | --- | --- |
| Experiment tracking and registry | MLflow for runs, data versions and the approved model | Core |
| Explanations | SHAP values give the three strongest reasons per score | Core |
| Model card | One page: data, intended use, limits, fairness results | Hardening |
| Fairness check | Score rates compared across invented groups that the model never sees | Hardening |
| Drift monitoring | Evidently report comparing this month’s inputs with training data | Advanced |
| Retraining pipeline | A scheduled GitHub Actions job retrains, evaluates and registers a candidate for approval | Advanced |

### Data and privacy

| Capability | How it is done here | When |
| --- | --- | --- |
| Migrations | Alembic for Python, EF Core migrations for .NET | Core |
| Synthetic data generator | Invented customers, policies, claims, estimates and photos, with a fixed random seed | Core |
| Retention jobs | Scheduled deletion per the retention table | Core |
| Row-level security | Handlers see only assigned claims, enforced in PostgreSQL as well as the API | Hardening |
| Personal data detection | Presidio on file text before storage in traces | Core |
| Column encryption | Names and contact details encrypted with a key kept outside the database | Hardening |
| Data subject requests | Endpoints to export or erase a customer’s data, with the audit trail kept as IDs | Hardening |

### Security

| Capability | How it is done here | When |
| --- | --- | --- |
| Sign-in | Keycloak, with separate roles for staff and customers | Core |
| Role and assignment checks | Roles plus claim assignment, checked in API, database and MCP server | Core |
| Threat model | A STRIDE threat model page, reviewed each phase | Hardening |
| OWASP coverage | A checklist against the OWASP API Top 10 and the LLM Top 10 | Hardening |
| Security headers | Content Security Policy and strict transport headers on the web app | Hardening |

### Web app

| Capability | How it is done here | When |
| --- | --- | --- |
| Handler workspace | Claim list, evidence viewer with highlighted sources, clause panel, decision form | Core |
| Server state | TanStack Query with the generated API client | Core |
| Accessibility | Keyboard-only use and axe checks in CI | Core |
| Customer portal | Report a claim, upload files, answer questions | Hardening |
| Team-lead dashboard | Queue, deadlines, overrides and cost per claim | Hardening |
| Translations | English and Romanian | Advanced |

### Governance

| Capability | How it is done here | When |
| --- | --- | --- |
| Design decision records | One page per decision in `docs/decisions/` | Core |
| Data protection note | What is stored, why, for how long | Core |
| AI system card | Purpose, models, human oversight, known limits, evaluation results | Hardening |
| Risk register | AI and security risks with owner and status | Hardening |
| Human oversight report | Monthly numbers: overrides, blind re-decisions, time to decide | Advanced |

## First release in one month

The first release ships in 4 weeks, by 17 January 2027, with Claude writing most of the code and Adrian reviewing it, writing the payout code and writing the expected results for the test claims. It is version 1 with a working handler screen and the key production patterns. Everything else in this document is the expansion that follows.

### What is in and what waits

| Area | In the first release | Waits for the expansion |
| --- | --- | --- |
| Claims | Text claims plus digital PDF estimates and police reports | Scans and photos, read locally with Docling and a vision model (done in Phase 3) |
| Policy search | One product (Comprehensive) in two yearly versions; hybrid search, date filter, contextual clause headers, clause references, exact-quote check | Reranking, other products, advanced RAG types |
| Agents | Intake, coverage and review agents in the LangGraph workflow, with saved state, customer question, one recheck and decision routing | Copilot, A2A, AG-UI |
| Money | Line-based payout in code, with limit, excess and VAT | Betterment, sub-limits per cover type |
| Fraud | Simple rules give a score and reasons | Machine learning model, MLflow |
| MCP | .NET 10 policy service as an MCP server with the four read-only tools, current stateless specification | Resources, prompts, other MCP servers, OAuth |
| People | Test users with customer, handler, team-lead and fraud-specialist roles | Keycloak, full customer portal |
| Web app | Handler screen: claim list, evidence, quoted clauses, approve or reject, live status | Dashboard, translations |
| Quality | 20 test claims with expected results, 5 of them attacks, run in CI as a release gate; Langfuse tracing | 60 + 15 claims, LLM judge, red teaming |
| Platform | Docker Compose, GitHub Actions, PostgreSQL job table | Kubernetes on a local kind cluster; Azure is optional |
| Records | Audit log and decision letter from a template | Retention jobs, data subject requests |

The first release runs locally with Docker Compose and a model on Ollama, and the demo is recorded from there. The later phases also run locally; Azure is an optional part at the end.

### Four weeks

| Week | Dates | Claude builds | Adrian does |
| --- | --- | --- | --- |
| 1 Foundations | 21–27 Dec | Repository layout, Docker Compose with PostgreSQL and pgvector, FastAPI skeleton, CI pipeline, invented policy in two versions, .NET MCP policy service with four tools | Writes the payout function to the tests provided; reviews pull requests |
| 2 Policy search | 28 Dec – 3 Jan | Clause loading with contextual headers, hybrid date-aware search, coverage agent with structured output and quote check, evaluation runner | Writes 20 test claims with expected results |
| 3 Workflow | 4–10 Jan | LangGraph workflow with checkpointer, intake from text and PDF, fraud rules, payout, review and recheck, customer question, decision routing, audit log, API with live status | Reviews and runs the workflow tests; tries to break it |
| 4 Release | Started 22 Dec; due by 17 Jan | Local release without Azure: React handler screen first, then PDF upload, test users with roles, model review agent, model-call records (agent\_run) with Langfuse tracing, decision letter, release gate in CI, attack claims, README | Records the three-minute demo; adds the project to the CV |

**Status on 22 December 2026:** the code of all four weeks is merged. Still open are the expected results for 15 of the 20 test claims, four of the five attack claims, and the demo video.

Weeks 1 and 2 include Christmas and New Year, so week 2 is kept lighter on Adrian’s side.

**Done when** Ana’s claim, entered as text with a PDF estimate, pauses for the police report, resumes after a worker restart, reaches the handler with €1,400 and its clauses, is approved, and produces a letter, and when the 20 test claims pass the gate in CI.

### After the first release

The phases below and the production coverage map become the expansion. Phase 0 to 2 work is already done by then, so the expansion starts with Phase 3 (documents and photos) and continues through Phase 10. Two search items from Phases 1 and 2, reranking and the query rewrite, move to Phase 4, where the larger test set can show whether they help.

## Build plan

Each phase ends with something that works. If time runs out after phase 2, there is still a complete project to show.

*Chart: A complete first version is ready after week 7 of 14 (estimate at 8 to 10 hours a week, about 110 to 140 hours in total)*

Week\
0\. Foundations\
1\. Policy search (RAG)\
2\. Agent workflow and approval\
3\. Documents and photos\
4\. Fraud model and quality tests\
5\. Local Kubernetes and security\
6\. Demo and CV\
Version 1\
Full version

The original task lists added up to about 170 hours against a budget of 112 to 140 (14 weeks at 8 to 10 hours). The phases below are rebalanced to fit as closely as possible; the hours are estimates to replace with real numbers after Phase 0.

| Phase | Budget (h) | Estimate after changes (h) | What moved |
| --- | --- | --- | --- |
| 0 Foundations | 16–20 | \~18 | .NET policy service moved to Phase 2; a fake stands in |
| 1 Policy search | 16–20 | \~23 | Contextual retrieval and reranking added |
| 2 Workflow and approval | 24–30 | \~32 | Minimal handler screen; clause highlighting moved to Phase 3; bounded corrective search added |
| 3 Documents and photos | 16–20 | \~21 | Estimate lines, highlighting and hidden-instruction checks added |
| 4 Fraud and quality | 16–20 | \~22 | Test claims written 5 a week from week 3; model cascade, prompt caching and batch evaluation added |
| 5 Local platform and security | 16–20 | \~18 | Local tools in place of Azure, which moves to an optional last part; estimate not yet redone |
| 6 Demo and CV | 8–10 | \~10 | Nothing |

The total is about 144 hours, a few hours above the top of the budget. If time runs short, cut reranking first (keep it only if retrieval misses clauses), then the Helm check on kind.

### Phase 0: Foundations (weeks 1–2)

- [ ] Learn Python by writing the payout code and its tests
- [x] Create the repository, Docker Compose file and test pipeline
- [ ] Write one policy in two versions, and 10 test claims with expected results
- [ ] Write an in-memory fake of the policy service behind the same interface, and start writing 5 test claims a week from week 3

**Done when** every push runs the tests and the API can create a claim.

### Phase 1: Policy search (weeks 3–4)

- [x] Load the clauses into PostgreSQL with pgvector
- [x] Build the search by date, meaning and words, with contextual clause headers
- [x] Build the coverage agent with exact quotes
- [ ] Run the 10 test claims automatically

**Done when** the right clause is among the eight results for at least 9 of 10 claims, and every quote is found.

### Phase 2: Agent workflow and approval (weeks 5–7)

- [x] Build the LangGraph workflow with saved state in PostgreSQL
- [x] Add payout and review, with simple rules as a temporary fraud score
- [x] Add both pauses, the question limit and routing to specialist or team lead
- [x] Build the .NET policy service with its four MCP tools
- [x] Build a minimal handler screen: claim list, evidence, quoted clauses, approve or reject
- [x] Add test users with roles and live status updates
- [x] Write the audit log and the decision letter template

**Done when** a text claim goes from report to decision, even if the worker restarts in between. An automatic workflow test stops the worker between the two pauses and checks that the claim reaches Approved with one audit row per step. Record a first demo video.

### Phase 3: Documents and photos (weeks 8–9)

- [x] Add file upload with type and size checks
- [x] Read scanned estimates and reports locally with Docling
- [x] Describe photos with a vision model on Ollama and compare them with the estimate
- [x] Store the estimate lines in estimate\_line, and highlight the source of each fact on the page
- [x] Add the hidden-instruction checks: spotlighting and a local classifier (Prompt Injection Guard)

**Done when** Ana’s example claim works with real PDF files and photos.

### Phase 4: Fraud model and quality tests (weeks 10–11)

- [x] Generate the invented claims and train the fraud model
- [x] Track versions in MLflow
- [x] Finish the test set at 60 claims plus 15 hidden ones (55 and 15 of the expected results are drafts to confirm)
- [x] Add the release gate to the pipeline
- [ ] Record prompts, tokens and cost in Langfuse; add the model cascade, prompt caching and batch evaluation
- [ ] Add reranking and one query rewrite, and keep each only if it beats hybrid search on the test claims

**Done when** a bad prompt change is blocked automatically.

### Phase 5: Local Kubernetes, sign-in and security (weeks 12–13)

- [x] Describe the whole platform in a Helm chart and run it on a local kind cluster
- [x] Replace the test users with Keycloak sign-in for staff and customers
- [x] Install the Helm chart on kind in GitHub Actions and run a smoke test
- [x] Use Keycloak tokens between services, and add Grafana dashboards and alerts

**Done when** a new environment can be created from the repository alone.

### Phase 6: Demo and CV (week 14)

- [ ] Write the README with the diagram, results and known limits
- [ ] Record a three-minute video
- [ ] Check that someone else can start the app on their own PC by following LAUNCH.md
- [ ] Add the project to the CV with measured numbers

**Done when** someone who has never seen the project understands it in five minutes.

### Weeks 15 to 28: production edition

Phases 7 to 10 build the Hardening and Advanced parts of the production coverage map. At 8 to 10 hours a week they add about 112 to 140 hours, for roughly 255 to 285 hours in total. They are packed tightly, so the Advanced items in Phases 9 and 10 are the buffer: if a phase runs over, move its last items to the backlog rather than stretch the dates.

### Phase 7: Production platform (weeks 15–18)

- [ ] A production-like environment on kind, plus a temporary cluster per pull request in GitHub Actions
- [ ] Kubernetes network policies, so only the services that need the database can reach it
- [ ] Malware scanning on uploads with ClamAV; blue-green and canary releases on kind
- [ ] YARP gateway with rate limits, idempotency keys and API versioning; Redis cache; feature flags
- [ ] SBOM and image signing, Pact contract tests, ZAP scan, k6 load test, chaos test
- [ ] Row-level security, column encryption, data subject endpoints, threat model and OWASP checklist
- [ ] Service level objectives, dashboards and a monthly cost report

**Done when** a change goes from pull request to a preview environment, passes every security and load check, and reaches production with a canary, all without manual steps.

### Phase 8: Product and AI hardening (weeks 19–21)

- [ ] Customer portal, team-lead dashboard and email notifications
- [ ] Parent and child retrieval, multi-query and HyDE rewriting, similar past claims
- [ ] Custom tools: VIN check, historical weather, geocoding, parts prices, depreciation
- [ ] Documents MCP server with the tasks extension, input requests, MCP prompts and OAuth
- [ ] AI gateway with fallback to a second local model, groundedness check, shadow mode and online evaluation
- [ ] Fraud model card and fairness check, AI system card and risk register

**Done when** a hail claim is checked against recorded weather automatically, and a new prompt can run in shadow mode for a week before it is switched on.

### Phase 9: Advanced AI (weeks 22–25)

- [ ] Handler copilot: supervisor agent, conversational RAG with citations, preference memory
- [ ] Agentic RAG router, GraphRAG summaries of the handling guide, text-to-SQL for team-lead questions
- [ ] Claims MCP server for people, MCP gateway, wording-change subscriptions
- [ ] Fraud specialist agent in .NET (Microsoft Agent Framework) called through A2A
- [ ] Live agent steps in the web app through AG-UI; vision-based page retrieval if OCR misses fields
- [ ] PyRIT red-team run and a model upgrade drill

**Done when** a handler asks the copilot “why was line 7 removed?” and gets an answer with the clause and page, and the red-team run changes no recommendation.

### Phase 10: Advanced platform and final release (weeks 26–28)

- [ ] Two invented insurers with row-level tenant separation; signed partner webhooks; repair shop finder
- [ ] Argo CD on kind, a tested database restore, and Checkov
- [ ] Runbooks, a practice incident write-up, hourly synthetic claim
- [ ] Fraud drift report and scheduled retraining pipeline
- [ ] Romanian policies and interface; monthly human oversight report
- [ ] Update the README, video and CV with the production numbers

**Done when** the system can be rebuilt on a clean computer from the repository, restored from backup within the 4-hour target, and every item on the coverage map is marked built or consciously dropped.

### Optional: Azure edition

This part comes after everything else and has no date. No AI feature or phase depends on it. Each task swaps one local tool for an Azure service behind the same interface.

- [ ] Describe the Azure resources in Terraform, with budgets, tags and Azure Policy
- [ ] Host the services on Container Apps, with managed identities and Key Vault
- [ ] Move to Azure Database for PostgreSQL, Blob Storage and Service Bus
- [ ] Switch the models to Azure OpenAI by setting, and compare them with the local models on the test claims
- [ ] Try Document Intelligence, Content Safety, Entra ID and API Management in place of the local tools
- [ ] Add private networking, Front Door and Application Insights
- [ ] Open a public demo with a daily cost limit

**Done when** the same test claims pass in Azure, and the app still runs locally with no Azure account.

## Python for a .NET developer

Most .NET concepts have a close Python equivalent, so the first two weeks can focus on the differences.

| In .NET | In Python | Main difference |
| --- | --- | --- |
| Minimal API | FastAPI | Parameters are read from type hints |
| Records and FluentValidation | Pydantic models | Data is validated when it is created |
| Entity Framework migrations | SQLAlchemy with Alembic | Review generated migrations carefully |
| NuGet and `.csproj` | uv and `pyproject.toml` | Commit the lock file |
| xUnit and Moq | pytest, fixtures and `unittest.mock` | Plain `assert` statements |
| Roslyn analyzers | Ruff and mypy | Types are checked by a tool, not at run time |
| Built-in dependency injection | FastAPI `Depends` | Outside the API, pass objects by hand |
| `Task` and `await` | `asyncio` | One blocking call stops all others in that process |
| `IOptions` | pydantic-settings | Reads environment variables into a class |
| Polly | tenacity | Retries as a decorator |
| `decimal` | `Decimal` | Create it from text, never from a float |

### Repository layout

```text
InsuranceClaimsAIPlatform/
├── services/
│   ├── api/               FastAPI: claims, files, decisions
│   ├── documents/         reading uploaded files, for the API and the worker
│   ├── worker/            in src/claims_worker/:
│   │   ├── workflow/      the graph and its steps
│   │   ├── agents/        intake, coverage, review, documents, photos, search query
│   │   ├── prompts/       one file per agent
│   │   ├── rules/         payout, fraud score and its trained model
│   │   └── retrieval/     loading and finding clauses
│   └── policy-service/    .NET 10 with MCP tools
├── web/                   React and TypeScript
├── e2e/                   browser tests of the whole platform
├── ml/                    training the fraud model, comparing search methods
├── evals/                 test claims, expected results, release gate
├── data/                  invented policies and sample PDFs
├── infra/                 database setup, Langfuse for your PC, Helm chart, kind cluster
├── docs/                  architecture, tests, walkthroughs, decisions
├── .github/workflows/     delivery pipeline
├── compose.yaml
└── README.md
```

The `rules` folder imports no AI library. This keeps the payout and the fraud score easy to read, test and explain.

Prompts live in `services/worker/src/claims_worker/prompts/`, one file per agent; the prompt version is a hash of the text, stored with each recommendation. A prompt change is a pull request that triggers the AI quality tests.

`docs/decisions/` has one page per decision: one Python workspace; payout in code with the model proposing excluded lines only; MCP for the .NET service; search in PostgreSQL by clause, with checked quotes; job table instead of a message broker; Keycloak sign-in on the app’s own address. Still to write: fixed graph instead of free agents; a person decides every claim; local models and Docker instead of Azure.

## Decisions and risks

Every design decision below has a cost, and interviewers will ask about it.

| Decision | Reason | Cost |
| --- | --- | --- |
| Fixed graph instead of agents that choose their own path | Predictable, testable and easy to audit | Less flexible with unusual claims |
| PostgreSQL for vectors too | One database to run, and filters work with normal SQL | A dedicated search service scales further |
| Code for payout | Exact and repeatable | Policy rules must be written by hand |
| Python with one .NET service | Matches companies that add AI to an existing system | Two languages to build and deploy |
| Local models and Docker instead of Azure | No running cost, private, and anyone can run it | Small models make more mistakes, and the project shows no cloud deployment unless the optional part is built |
| A person decides every claim | Safer, and easier to defend under EU rules | No fully automatic claims |
| Invented data only | No privacy or ownership problems | Results do not prove real-world accuracy |

| Risk | Sign | Response |
| --- | --- | --- |
| The project grows too large | Phase 2 is not finished by week 9 | Drop Keycloak first, then photos and the fraud model, finish version 1 |
| Learning Python takes longer | Phase 0 takes over three weeks | Build the first web screen later, use the API page instead |
| A model is retired | Retirement notice from the provider | Change the model setting, run the 60 test claims |
| Package versions break the build | Pipeline fails after an update | Lock versions, update once a month |
| Local models are not accurate enough | The full test run stays below the gate; the first one matched 3 of 5, the one of 23 December 2026 26 of 28 | Improve the prompts, then try a larger local model; a cloud model is the last choice |
| Someone else’s material enters the project | A text or image without a clear source | Write every policy yourself and record the license of each image |

## CV, demo and interviews

Add the project to the CV after phase 2, marked “in progress”, and list only what already works.

### CV entry

Replace each bracket with a measured number, or delete that part.

> **Insurance Claims AI Platform** · personal project
>
> Python, FastAPI, LangGraph, PostgreSQL (pgvector), .NET 10, React, TypeScript, Docker, Kubernetes, Ollama

- Designed a multi-agent claims workflow with human approval, saved state and recovery after a restart.
- Built RAG over versioned policy documents, with date-aware search and an exact quote check on every answer.
- Created a 60-claim test suite that blocks weak releases: \[correct\] of 60 coverage answers correct in \[seconds\] seconds per claim.
- Connected Python agents to a .NET policy service through MCP, with read-only access.
- Ran language, vision and embedding models locally with Ollama, with tracing from the web app to each model call.

### Three-minute demo

1. Submit Ana’s claim and show the pause for the missing police report.
2. Open the recommendation and click from €1,400 to the exact clause.
3. Upload the estimate with a hidden “approve this claim” instruction and show that nothing changes.
4. Approve as a handler and open the audit history.
5. Show the test results and the tokens and time that claim used.

### Questions to prepare

| Question | Short answer |
| --- | --- |
| Why several agents instead of one prompt? | Each step has its own tools, tests and failure handling |
| How do you know it works? | 60 claims with known answers, checked before each release |
| What happens when the model is wrong? | Quote checks catch some errors, review catches others, and a person decides |
| How do you handle prompt injection? | Files are treated as data, tools are read-only, and code sets the amount |
| Why pgvector and not a vector database? | Date and product filters matter more here than very large scale |
| Why Python and .NET together? | AI tools are strongest in Python, while many company systems run on .NET |
| What would you change for a real insurer? | Legal review, real accuracy tests, load tests and a trial with handlers |
| What was the hardest bug? | Write this one down when it happens |
| Why MCP for an internal service? | It shows the standard protocol agents use for tools. REST would also work; the tools stay read-only either way |
| Is this multi-agent orchestration? | Yes: a LangGraph workflow with three specialised agents and fixed routing. The agents do not choose the next step, so claims stay predictable and auditable |
