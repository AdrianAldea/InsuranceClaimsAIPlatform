# Insurance claims AI platform

Dec 20, 2026 · Adrian ALDEA

## Summary

The platform takes a car insurance claim from the first report to a payout recommendation. A claims handler makes every final decision.

AI agents read the documents and photos, check the policy wording, assess fraud risk and review the result. A model may propose which repair lines to exclude, each tied to a policy clause, but every amount is calculated by ordinary code, never by a language model.

- **Version 1 (week 7):** a claim entered as text goes through the agents. The handler sees the policy clauses behind the recommendation, then approves or rejects it.
- **Full version (week 14):** adds photos, scanned documents, the fraud model, automatic quality tests and Azure hosting.

**Main technologies:** Python, FastAPI, LangGraph, LangChain, RAG with PostgreSQL and pgvector, MCP, Azure OpenAI, .NET 10, React, TypeScript, Docker, Kubernetes, Terraform, GitHub Actions and Azure.

All customers, policies and claims are invented. Targets and time estimates are proposals, to be checked against real measurements during the build.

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
| Model and document-reading cost per claim | Under $0.10, including Document Intelligence pages and image tokens |
| Failed claims that need a developer | Under 1% |
| Accessibility | Handler screen usable by keyboard only |
| Personal data in application logs | None, enforced by a log filter and a test; traces with claim text follow the retention table |

## Architecture

Three services do the work: a Python API, a Python agent worker and a .NET policy service. A slow model call therefore never blocks the web app.

*Diagram: Only the agent worker talks to the AI models (system architecture · full version)*

Five rules keep the design simple:

- **Models are behind one interface.** Changing from Azure OpenAI to Ollama is a setting, not a code change, for text steps. Vision steps and the release gate use the cloud model, because small local models often fail strict structured output.
- **Code decides anything that can be calculated.** Models only read language and images, and explain.
- **Agents cannot write business data.** They return typed results, and the worker validates and stores them.
- **Every message can arrive twice.** The worker uses the claim ID and step name to ignore repeats.
- **Version 1 starts smaller.** It uses a PostgreSQL job table instead of Service Bus and text claims instead of files. Both sit behind interfaces, so later phases can replace them.

**Who owns which data.** The .NET policy service owns customers, policies, policy terms and claim history. The Python side owns claims, files, extracted facts, estimate lines, agent runs, recommendations and decisions. Each side writes only its own tables.

**Service-to-service access.** The worker calls the MCP server with a managed identity token in Azure and a shared development token locally. The MCP server checks the caller and the claim’s customer on every call.

**Model limits.** Model calls retry 429 and 5xx answers with backoff (tenacity), respecting the retry-after header, and each worker caps how many model calls run at once. If the model stays unavailable, the claim moves to Needs attention instead of failing silently.

## Tools and technologies

No single stack matches every job ad, so this one covers the skills that appear most often and still fits one coherent product.

*Chart: Python, APIs and RAG lead the job ads, and the project uses all three (onetworesume.com · 834 job ads from 515 employers, 23 October 2026 · named skills at 12% or more)*

Generic entries such as “LLMs” (79%) and “machine learning” (26%) are left out of the chart. [The source](https://www.onetworesume.com/skills/ai-engineer) does not say which countries it covers. [A second study](https://aishippinglabs.com/blog/what-is-an-ai-engineer-based-on-job-descriptions) of 889 roles includes Berlin, Amsterdam and London. It shows the same leaders, with Docker, CI/CD and Kubernetes each near 30%.

### AI and data

| Job | Technology | Why this one | Alternative |
| --- | --- | --- | --- |
| Agent orchestration | **LangGraph** with **LangChain** | Saves state and supports pauses for approval; LangChain is in 22% of the ads | Microsoft Agent Framework |
| Language and vision models | **Azure OpenAI** through Microsoft Foundry | Enterprise access control and EU regions | Claude, Gemini |
| Local development model | **Ollama** | Free test runs without sending data out | Cheapest cloud model |
| Search for RAG | **PostgreSQL** with **pgvector** | One database for data, text search and vectors | Azure AI Search, Pinecone |
| Reading documents | **Azure Document Intelligence** | Keeps tables and page positions | Docling |
| Agent tools | **MCP** | Standard protocol, with Python and C# SDKs | Direct REST calls |
| Quality tests for AI | **DeepEval** with pytest | Runs in the normal test pipeline | Ragas |
| AI tracing and cost | **Langfuse** | Shows each prompt, answer, token count and cost | LangSmith |
| Safety | **Pydantic** checks, Azure AI Content Safety | Blocks invalid output and flags injected instructions | NeMo Guardrails |
| Fraud model | **scikit-learn** with **MLflow** | Simple, explainable, with tracked versions | XGBoost, PyTorch |

### Application and platform

| Job | Technology | Why this one | Alternative |
| --- | --- | --- | --- |
| Main API | **Python 3.13**, **FastAPI**, Pydantic | The usual choice for Python AI services | Django |
| Database access | **SQLAlchemy** with Alembic | Closest to Entity Framework and migrations | Raw SQL |
| Policy system | **.NET 10** Minimal API | Shows Python AI working with an existing .NET system | Python service |
| Web app | **React**, **TypeScript**, Vite | Both appear in the job ads | Angular |
| Messaging | **Azure Service Bus** | Retries and a dead-letter queue are built in | RabbitMQ |
| Files | **Azure Blob Storage** | Cheap, with short-lived upload links | Amazon S3 |
| Sign-in | **Microsoft Entra ID** | Standard login and roles for staff; Entra External ID for customers | Keycloak |
| Containers | **Docker**, **Kubernetes** with Helm | Same images run locally, in tests and in the cloud | Docker only |
| Public demo hosting | **Azure Container Apps** | Scales to zero when nobody uses it | Azure Kubernetes Service |
| Infrastructure as code | **Terraform** | Works across clouds, in 11.6% of the second sample | Bicep |
| Delivery pipeline | **GitHub Actions** | Visible to anyone who opens the repository | Azure DevOps |
| Monitoring | **OpenTelemetry**, Application Insights | One trace from the web app to the model call | Grafana stack |
| Code quality | **pytest**, Ruff, mypy, uv | The common modern Python toolset | Poetry, Black |

### Deliberately left out

- **AWS (36%)** is asked for more often than Azure (24%). Azure stays because a second cloud doubles the work. Containers and Terraform keep a later move possible.
- **PyTorch (15%)** is not needed, because no neural network is trained here.
- **Kubernetes in the cloud** costs money every hour. The project runs Kubernetes locally and in GitHub Actions instead, and hosts the demo on Container Apps.

Package versions on 20 December 2026: LangGraph 1.3.5, MCP Python SDK 2.4.0, FastAPI 0.168.3, Pydantic 2.14.4 and scikit-learn 1.10.0. Pin exact versions in the lock file.

## Agents and orchestration

Three agents (intake, coverage and review) handle language and images. The fraud step scores risk with a plain machine learning model, not a language model, and plain code handles money and records. The order is fixed in a graph, so agents cannot skip a step.

*Diagram: The workflow waits for a person twice, and only code handles money (agent workflow · one claim)*

| Step | Input | Tools | Output | If it fails |
| --- | --- | --- | --- | --- |
| Intake | Claim text, files | Document reader, vision model | Facts with a page or photo link each, list of missing items | Ask the customer (at most twice), then a handler |
| Coverage | Facts, policy version | Clause search | Covered, not covered or unclear, with quoted clauses | Mark as unclear |
| Fraud | Facts, customer history | Fraud model, policy service | Score from 0 to 1 and the main reasons | Continue with “no score” shown |
| Payout | Covered items, limit, excess | None, plain code | Amount and each deduction | Set Needs attention and alert |
| Review | All results | Quote check, sum check | List of problems, or none | Show “not reviewed” to the handler |
| Handler decision | Full evidence | Web app | Approve, change, reject or send to a specialist | Claim stays open |

### The graph in code

This is the routing part of the workflow. An earlier version, without the question limit and decision routing, was run with test steps against PostgreSQL 16 and continued correctly in a new process after each pause. This version adds a limit on customer questions, a counter for the recheck, recheck only for coverage problems, and routing to a specialist or team lead. It has not been run yet; the Phase 2 workflow tests cover it.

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
g.add_edge("incomplete", "decision")          # a person decides with facts missing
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
- **Limit every loop.** Two customer questions, one recheck, two model retries and a 60-second timeout per step, then a person takes over.
- **Do not rename steps while claims are paused.** Let open claims finish first, or keep the old name.

### Deadlines

A scheduled job checks open claims every hour and sends the worker a message when a deadline passes. Deadlines are never a sleeping step inside the graph.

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

The coverage agent must return the clause number and an exact quote. Code then looks for that quote in the stored clause. A quote that cannot be found counts as an error, so the claim goes to recheck and then to a person.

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

| Table | Holds | Important fields |
| --- | --- | --- |
| `claim` | One row per claim | Status, policy number, incident date, amount claimed, assigned handler |
| `claim_file` | Uploaded files | Type, storage path, page count, content hash |
| `claim_fact` | Extracted facts | Name, value, source file, page position, confidence |
| `policy_clause` | Searchable policy text | Product, version, valid dates, clause number, embedding |
| `agent_run` | Every step that ran | Step, model, prompt version, tokens, cost, duration, result |
| `recommendation` | Result shown to the handler | Coverage, payout, fraud score, open problems, version |
| `decision` | Decisions by people | User, action, amount, reason, time |
| `audit_event` | Permanent history | Who, what, when; rows are only added, never changed |
| estimate\_line | Lines of the repair estimate | Claim, file, page, line number, description, part, labour or parts, net amount, VAT, betterment |

A claim moves through these statuses: Draft, Submitted, In progress, Waiting for customer, Ready for decision, With specialist, Needs attention, Approved, Rejected, Withdrawn, Closed. Needs attention means a technical failure that an administrator can retry. A new claim with the same policy, car and incident date as an open one is flagged as a possible duplicate.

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
| `POST /claims/{id}/files` | Get a short-lived upload link |
| `POST /claims/{id}/submit` | Start the agents |
| `GET /claims/{id}` | Read the claim, evidence and recommendation |
| `GET /claims/{id}/events` | Receive live status updates |
| `POST /claims/{id}/answers` | Send missing information and continue |
| `POST /claims/{id}/decision` | Approve, change, reject or refer |
| `GET /claims/{id}/audit` | Read the full history |

A decision includes the recommendation version. If the recommendation changed in the meantime, the API returns `409 Conflict` and the handler must look again.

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

With about 8% fraud in the data, a plain logistic model rarely reaches a score of 0.5. Choose the referral threshold from precision and recall on held-out claims, calibrate the scores, record the chosen value with the model version in MLflow, and report PR-AUC. The 0.5 used below is a starting value.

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
| Payout up to €5,000 and fraud score below 0.5 | Claims handler |
| Payout above €5,000 | Team lead |
| Fraud score 0.5 or higher | Fraud specialist first, then handler or team lead |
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
| Stolen secrets | Key in the repository | Managed identities, Key Vault, secret scanning |

### EU rules to know for interviews

- **AI Act:** the AI Act itself (Annex III, point 5(c)) lists [risk assessment and pricing in life and health insurance](https://www.eiopa.europa.eu/eiopa-publishes-opinion-ai-governance-and-risk-management-2025-08-06_en) as high-risk. The list does not name car claims. The project still follows the principles it lists: data governance, record-keeping, fairness, cyber security, explainability and human oversight.
- **GDPR, Article 22:** people have the right [not to be subject to decisions based only on automated processing](https://www.dataprotection.ie/en/individuals/know-your-rights/your-rights-relation-automated-decision-making-including-profiling) when these have legal or similarly significant effects. This is why a person really decides here, not only confirms.
- **Data kept:** claim files are deleted 90 days after a demo claim closes. The audit log keeps IDs, not names. Every other store follows the retention table below.

This section supports design choices and is not legal advice. A real insurer would need its own legal review.

### Data retention

| Store | Holds personal data | Kept |
| --- | --- | --- |
| Blob files | Yes | 90 days after close, then 7 days of soft delete |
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
| Average model and document-reading cost per claim | Under $0.10 |

With 60 claims, one claim is worth 1.7 percentage points. Treat a small change as noise, and repeat each run three times before comparing models. The gate uses the worst of the three runs.

### Test levels

| Level | What runs | When |
| --- | --- | --- |
| Unit | Payout, routing, quote check | Every commit |
| Contract | API and MCP tool formats | Every commit |
| Workflow | Full graph with fake model answers | Every commit |
| AI quality | 60 claims with the real model | Prompt, model or search changes, and weekly |
| End to end | Submit, approve and letter in a browser | Before release |

A second model scores only the clarity of explanations. Compare its scores with your own on 20 examples before trusting it.

Each month, the claims that handlers changed most often, grouped by reason code, become new test claims. The system improves through better prompts and tests, with no retraining.

## Running, monitoring and cost

The whole system starts on one computer with Docker, and the same images run in Azure.

| Part | On your computer | Public demo |
| --- | --- | --- |
| API, worker, policy service | Docker Compose | Azure Container Apps |
| Kubernetes check | Local kind cluster with Helm | The same check in GitHub Actions |
| Database | PostgreSQL container with pgvector | Azure Database for PostgreSQL |
| Files | Azurite | Azure Blob Storage |
| Queue | PostgreSQL job table | Azure Service Bus |
| Model | Ollama or the cloud model | Azure OpenAI |
| Sign-in | Test users | Microsoft Entra ID |
| Traces | Aspire dashboard | Application Insights |

### Delivery pipeline

1. Check formatting and types, then run the unit, contract and workflow tests.
2. Build the images and scan them for known vulnerabilities.
3. Install the Helm chart in a temporary Kubernetes cluster and run a smoke test.
4. Run the 60 test claims when prompts, models or search have changed.
5. Show the Terraform plan, wait for approval, then deploy.

### What to watch

| Signal | Alert when |
| --- | --- |
| Claims waiting in the queue | The oldest is older than 5 minutes |
| Failed steps | More than 2% in one hour |
| Model cost | More than $5 in one day |
| Handlers changing the recommendation | Twice the normal weekly rate |
| Claims marked “unclear” | Twice the normal weekly rate |

The demo has no real traffic, so these alerts are shown by replaying test claims.

The public demo uses prepared accounts or a one-time code, allows at most 5 claims a day per user, and the worker refuses new model calls once the day’s recorded cost passes the limit. Azure budgets only send alerts; they do not stop spending.

### Estimated cost

One claim needs about 22,000 input and 2,600 output tokens across the four agents. This is an assumption to replace with the numbers Langfuse records.

| Model | Price per million tokens, input / output | One claim | 60 test claims |
| --- | --- | --- | --- |
| Medium, such as GPT-6.1 Terra | $1.00 / $5.00 | $0.035 | $2.10 |
| Small, such as GPT-6 Luna | $0.10 / $0.50 | $0.0035 | $0.21 |

These are [OpenAI list prices on 20 December 2026](https://llm-track.com/model-prices/openai). Check that the model is offered in your Azure region and at what price. Start with the small model and use the medium one only where tests show a difference.

Reading files costs extra. Document Intelligence layout costs roughly $0.01 a page (check the current price), and four photos add vision tokens. A claim with 6 pages and 4 photos can add $0.06 or more, so measure it in Phase 3 and adjust the target if needed.

Container Apps has a [free monthly amount and charges nothing for usage at zero copies](https://azure.microsoft.com/en-us/pricing/details/container-apps/?cdn=disable). The database is the main fixed cost, so stop it between demos and set a budget alert. A stopped Azure PostgreSQL flexible server starts again by itself after 7 days, so schedule the stop weekly.

## Build plan

Each phase ends with something that works. If time runs out after phase 2, there is still a complete project to show.

*Chart: A complete first version is ready after week 7 of 14 (estimate at 8 to 10 hours a week, about 110 to 140 hours in total)*

The original task lists added up to about 170 hours against a budget of 112 to 140 (14 weeks at 8 to 10 hours). The phases below are rebalanced to fit; the hours are estimates to replace with real numbers after Phase 0.

| Phase | Budget (h) | Estimate after changes (h) | What moved |
| --- | --- | --- | --- |
| 0 Foundations | 16–20 | \~18 | .NET policy service moved to Phase 2; a fake stands in |
| 1 Policy search | 16–20 | \~20 | Nothing |
| 2 Workflow and approval | 24–30 | \~30 | Minimal handler screen; clause highlighting moved to Phase 3 |
| 3 Documents and photos | 16–20 | \~20 | Estimate lines added; highlighting added |
| 4 Fraud and quality | 16–20 | \~18 | Test claims written 5 a week from week 3 |
| 5 Azure and security | 16–20 | \~18 | Service Bus made optional |
| 6 Demo and CV | 8–10 | \~10 | Nothing |

### Phase 0: Foundations (weeks 1–2)

- [ ] Learn Python by writing the payout code and its tests
- [ ] Create the repository, Docker Compose file and test pipeline
- [ ] Write one policy in two versions, and 10 test claims with expected results
- [ ] Write an in-memory fake of the policy service behind the same interface, and start writing 5 test claims a week from week 3

**Done when** every push runs the tests and the API can create a claim.

### Phase 1: Policy search (weeks 3–4)

- [ ] Load the clauses into PostgreSQL with pgvector
- [ ] Build the search by date, meaning and words
- [ ] Build the coverage agent with exact quotes
- [ ] Run the 10 test claims automatically

**Done when** the right clause is among the eight results for at least 9 of 10 claims, and every quote is found.

### Phase 2: Agent workflow and approval (weeks 5–7)

- [ ] Build the LangGraph workflow with saved state in PostgreSQL
- [ ] Add payout and review, with simple rules as a temporary fraud score
- [ ] Add both pauses, the question limit and routing to specialist or team lead
- [ ] Build the .NET policy service with its four MCP tools
- [ ] Build a minimal handler screen: claim list, evidence, quoted clauses, approve or reject
- [ ] Add test users with roles and live status updates
- [ ] Write the audit log and the decision letter template

**Done when** a text claim goes from report to decision, even if the worker restarts in between. An automatic workflow test stops the worker between the two pauses and checks that the claim reaches Approved with one audit row per step. Record a first demo video.

### Phase 3: Documents and photos (weeks 8–9)

- [ ] Add file upload with type and size checks
- [ ] Read estimates and reports with Document Intelligence
- [ ] Describe photos with a vision model and compare them with the estimate
- [ ] Store the estimate lines in estimate\_line, and highlight the source of each fact on the page
- [ ] Add the hidden-instruction checks

**Done when** Ana’s example claim works with real PDF files and photos.

### Phase 4: Fraud model and quality tests (weeks 10–11)

- [ ] Generate the invented claims and train the fraud model
- [ ] Track versions in MLflow
- [ ] Finish the test set at 60 claims plus 15 hidden ones
- [ ] Add the release gate to the pipeline
- [ ] Record prompts, tokens and cost in Langfuse

**Done when** a bad prompt change is blocked automatically.

### Phase 5: Azure, Kubernetes and security (weeks 12–13)

- [ ] Describe the Azure resources in Terraform
- [ ] Move to Blob Storage, Entra ID for staff and Entra External ID for customers; Service Bus only if time allows
- [ ] Deploy to Container Apps, and test the Helm chart on kind
- [ ] Use managed identities and add the alerts

**Done when** a new environment can be created from the repository alone.

### Phase 6: Demo and CV (week 14)

- [ ] Write the README with the diagram, results and known limits
- [ ] Record a three-minute video
- [ ] Open a public demo with invented data and a daily cost limit
- [ ] Add the project to the CV with measured numbers

**Done when** someone who has never seen the project understands it in five minutes.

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
claims-ai/
├── services/
│   ├── api/               FastAPI: claims, files, decisions
│   ├── worker/
│   │   ├── graph.py       order of the steps
│   │   ├── agents/        intake, coverage, fraud, review
│   │   ├── rules/         payout and quote checks
│   │   └── search/        loading and finding clauses
│   └── policy-service/    .NET 10 with MCP tools
├── web/                   React and TypeScript
├── evals/                 test claims and expected results
├── data/                  invented policies and claim generator
├── infra/                 Terraform and Helm
├── docs/decisions/        one page per design decision
├── .github/workflows/     delivery pipeline
├── compose.yaml
└── README.md
```

The `rules` folder imports no AI library. This keeps money and evidence checks easy to read, test and explain.

Prompts live in `services/worker/prompts/`, one file per agent; the prompt version is the git hash of the file, stored in `agent_run.prompt_version`. A prompt change is a pull request that triggers the AI quality tests.

Start `docs/decisions/` with these pages: fixed graph instead of free agents; pgvector instead of a search service; payout in code with the model proposing excluded lines only; chunking by clause number; MCP for the .NET service instead of REST; a person decides every claim; job table first, Service Bus later; Container Apps for the demo, Kubernetes in tests only.

## Decisions and risks

Every design decision below has a cost, and interviewers will ask about it.

| Decision | Reason | Cost |
| --- | --- | --- |
| Fixed graph instead of agents that choose their own path | Predictable, testable and easy to audit | Less flexible with unusual claims |
| PostgreSQL for vectors too | One database to run, and filters work with normal SQL | A dedicated search service scales further |
| Code for payout | Exact and repeatable | Policy rules must be written by hand |
| Python with one .NET service | Matches companies that add AI to an existing system | Two languages to build and deploy |
| Container Apps for the demo | Low cost and little maintenance | Kubernetes is shown only in tests |
| A person decides every claim | Safer, and easier to defend under EU rules | No fully automatic claims |
| Invented data only | No privacy or ownership problems | Results do not prove real-world accuracy |

| Risk | Sign | Response |
| --- | --- | --- |
| The project grows too large | Phase 2 is not finished by week 9 | Drop Service Bus and Entra first, then photos and the fraud model, finish version 1 |
| Learning Python takes longer | Phase 0 takes over three weeks | Build the first web screen later, use the API page instead |
| A model is retired | Retirement notice from the provider | Change the model setting, run the 60 test claims |
| Package versions break the build | Pipeline fails after an update | Lock versions, update once a month |
| Demo costs rise | Budget alert | Daily limit, then stop the database |
| Someone else’s material enters the project | A text or image without a clear source | Write every policy yourself and record the license of each image |

## CV, demo and interviews

Add the project to the CV after phase 2, marked “in progress”, and list only what already works.

### CV entry

Replace each bracket with a measured number, or delete that part.

> **Insurance Claims AI Platform** · personal project
>
> Python, FastAPI, LangGraph, PostgreSQL (pgvector), .NET 10, React, TypeScript, Docker, Kubernetes, Terraform, Azure

- Designed a multi-agent claims workflow with human approval, saved state and recovery after a restart.
- Built RAG over versioned policy documents, with date-aware search and an exact quote check on every answer.
- Created a 60-claim test suite that blocks weak releases: \[correct\] of 60 coverage answers correct at $\[cost\] per claim.
- Connected Python agents to a .NET policy service through MCP, with read-only access.
- Deployed to Azure with Terraform and GitHub Actions, with tracing from the web app to each model call.

### Three-minute demo

1. Submit Ana’s claim and show the pause for the missing police report.
2. Open the recommendation and click from €1,400 to the exact clause.
3. Upload the estimate with a hidden “approve this claim” instruction and show that nothing changes.
4. Approve as a handler and open the audit history.
5. Show the test results and the cost of that claim.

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
