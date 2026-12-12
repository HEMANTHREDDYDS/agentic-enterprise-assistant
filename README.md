# Agentic Enterprise Assistant

[![CI](https://github.com/HEMANTHREDDYDS/agentic-enterprise-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/HEMANTHREDDYDS/agentic-enterprise-assistant/actions/workflows/ci.yml)

An AI assistant that answers business questions from company data
and policy documents, writes a checked report with charts, and
exports it only after a person approves it.

It runs fully on a laptop. The language model (Ollama,
`qwen2.5:7b`), the database and the ML tracking are all local, so
no company data is sent to an outside AI service.

## The problem

Business teams ask questions like "who is likely to leave, and
what does our policy say we should do?". The answer sits in
several places at once: customer records in a database, rules in
policy documents, and risk scores from a machine learning model.
Pulling it together by hand is slow, and a chatbot that answers
straight from an LLM can invent numbers or be talked into
changing data.

This project answers such questions with a team of specialised
AI agents that read data only through checked, read-only tools,
cite every source, have their numbers checked automatically, and
cannot publish a report until a person approves it.

## What it does

Ask a question in plain English, for example:

> "Analyse customer churn, identify the highest churn contract
> type and recommend actions based on company retention policy."

and then a follow-up such as *"What actions should we take for
that segment?"*

1. A **supervisor agent** plans the work and picks the specialists
   it needs.
2. The **SQL agent** writes a query, which is checked for safety
   and run with a read-only database account.
3. The **research agent** finds the relevant policy text (RAG).
4. The **analytics agent** calculates the KPIs and charts.
5. The **reporting agent** writes the report, and the
   **validation agent** checks the numbers and citations against
   the evidence.
6. The report is **paused for human approval**. Only after an
   authorised reviewer approves the exact version they saw is it
   exported to PDF and Markdown.

You can use it from a web app (Streamlit), a REST API (FastAPI)
or a command-line chat.

## Key features

- **Multi-agent workflow** with LangGraph: planning, conditional
  routing, bounded retries and self-correction.
- **Safe text-to-SQL:** every query is parsed and checked against
  allowed tables and functions, then run read-only with a
  timeout and a 500-row limit.
- **RAG over policy documents** with sentence-transformer
  embeddings and pgvector, with source citations.
- **Churn prediction model** trained, tracked and registered with
  MLflow, so the assistant can answer "who is likely to churn".
- **MCP tool server:** agents reach data only through a Model
  Context Protocol server with per-tool authorisation.
- **Human-in-the-loop approval** tied to a SHA-256 digest of the
  report, so a changed report can't be exported under an old
  approval.
- **Memory:** conversations persist across restarts, with
  per-user long-term memory.
- **Login and roles:** Argon2id passwords, JWT tokens, account
  lockout, analyst and approver roles, audit log.
- **Evaluation and monitoring:** 40 test questions across five
  suites, logged to MLflow, with a quality gate; per-request
  latency, token and error metrics.
- **Docker and CI:** the API and web app run as hardened, non-root
  containers; GitHub Actions runs the tests, builds the image and
  scans for secrets on every pull request.

## Architecture

The system has four layers. Each layer talks only to the one
below it, and the agents never get direct access to the database.

```mermaid
flowchart TB
    subgraph L1["1. User interfaces"]
        UI[Streamlit web app<br/>frontend/app.py]
        CLI[Command-line chat<br/>workflows/run_agent.py]
    end

    subgraph L2["2. API and control"]
        API[FastAPI<br/>login, roles, approvals, downloads]
        R[EnterpriseRunner<br/>threads, memory, approval checks, metrics]
    end

    subgraph L3["3. Agents (LangGraph)"]
        S[Supervisor<br/>plans the tasks]
        SQL[SQL agent]
        RE[Research agent]
        AN[Analytics agent]
        REP[Reporting agent]
        V[Validation agent]
        HA{Human approval}
    end

    subgraph L4["4. Data and models"]
        MCP[MCP tool server<br/>read-only tools]
        DB[(PostgreSQL + pgvector<br/>customers, sales, tickets,<br/>documents, churn predictions)]
        MEM[(Memory database<br/>threads, approvals,<br/>users, audit log)]
        LLM[Ollama<br/>qwen2.5:7b, local]
        ML[MLflow<br/>churn model registry]
    end

    UI -->|HTTP + login token| API
    API --> R
    CLI --> R
    R --> S
    S --> SQL & RE & AN
    AN --> REP --> V --> HA
    SQL & RE -->|tool calls| MCP
    MCP -->|read-only database roles| DB
    R --> MEM
    S & SQL & REP -.->|prompts| LLM
    ML -->|scores| DB
```

| Layer | What it does | Main code |
|---|---|---|
| User interfaces | Web app for chat, approvals and downloads; a command-line chat for development | `frontend/`, `workflows/run_agent.py` |
| API and control | Checks who you are and what you may do; keeps conversations and approvals; records run metrics | `backend/`, `workflows/persistent_runner.py`, `memory/` |
| Agents | Plans the work, gets the data, writes and checks the report, waits for approval | `agents/`, `workflows/graph.py` |
| Data and models | Read-only tools over the business data and documents; local LLM; churn model | `mcp_server/`, `database/`, `rag/`, `ml/` |

### Workflow graph

The LangGraph workflow, generated from the code by
`python -m workflows.visualise_graph` (solid lines are fixed
steps, dotted lines are decisions):

<details>
<summary>Show the full graph</summary>

```mermaid
graph TD;
	__start__([<p>__start__</p>]):::first
	supervisor(supervisor)
	dispatcher(dispatcher)
	sql(sql)
	research(research)
	analytics(analytics)
	reporting(reporting)
	validation(validation)
	prepare_approval(prepare_approval)
	human_approval(human_approval)
	approval_stop(approval_stop)
	finalise(finalise)
	failure(failure)
	__end__([<p>__end__</p>]):::last
	__start__ --> supervisor;
	analytics --> dispatcher;
	dispatcher -.-> analytics;
	dispatcher -.-> failure;
	dispatcher -.-> reporting;
	dispatcher -.-> research;
	dispatcher -.-> sql;
	human_approval -.-> approval_stop;
	human_approval -.-> finalise;
	prepare_approval --> human_approval;
	reporting -.-> failure;
	reporting -.-> validation;
	research --> dispatcher;
	sql --> dispatcher;
	supervisor -. &nbsp;end&nbsp; .-> __end__;
	supervisor -.-> dispatcher;
	supervisor -.-> failure;
	validation -.-> failure;
	validation -.-> prepare_approval;
	validation -.-> reporting;
	approval_stop --> __end__;
	failure --> __end__;
	finalise --> __end__;
	reporting -.-> reporting;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

</details>

## User interface

The web app (`streamlit run frontend/app.py`) has a login page
and three tabs. These screenshots are from a real run with demo
users and the local model.

**1. Ask a question.** An analyst (alice) asks in plain English.
The agents answer in about half a minute, and the draft report
appears with its findings and the policy it relied on.

![Conversation tab with a draft report awaiting approval](docs/images/ui_conversation.png)

**2. Review and approve.** An approver (carol) sees every report
waiting for a decision, reads it in full (findings,
recommendations, limitations, evidence) and approves or rejects it.

![Approvals tab with the draft report open for review](docs/images/ui_approvals.png)

**3. Download.** After approval the report is exported once, as
PDF and Markdown, with who approved it and when.

![Reports tab with PDF and Markdown downloads](docs/images/ui_reports.png)

| Screen | What you can do |
|---|---|
| Login | Sign in with a user id and password. Accounts are created by an administrator (`python -m backend.users`); there is no self sign-up. |
| Sidebar | See who you are and your role, start a new conversation, switch between past conversations, and save preferences or project notes the assistant should remember. |
| Conversation | Ask questions in plain English. Follow-up questions ("and for one-year contracts?") use the earlier messages. When a draft report is ready it appears here with **Approve and export** and **Reject** buttons. |
| Approvals | Approvers see every report waiting for a decision, from any user. |
| Reports | Download approved reports as PDF or Markdown, with who approved them and when. |

Roles: an **analyst** can ask questions and approve their own
reports; an **approver** can also approve other people's reports.
Setting `AUTH_REQUIRE_INDEPENDENT_APPROVAL=true` requires an
approver other than the person who asked; the person who asked
can still read the draft and download the approved report.

For a step-by-step demo script, see [docs/demo.md](docs/demo.md);
for design trade-offs and interview notes, see
[docs/interview-guide.md](docs/interview-guide.md).

The same functions are available as a REST API; its interactive
documentation is at http://127.0.0.1:8000/docs.

## How a result is produced

This is what happens after you press Enter on a question.

```mermaid
sequenceDiagram
    actor U as User
    participant W as Web app
    participant A as API
    participant S as Supervisor
    participant T as SQL / Research / Analytics agents
    participant M as MCP tools (read-only)
    participant RV as Reporting + Validation
    participant H as Approver

    U->>W: Ask a question
    W->>A: POST /threads/{id}/questions (login token)
    A->>S: Question + recent messages + saved preferences
    S->>T: Plan: which agents, which tasks
    T->>M: SQL query (checked first) / document search
    M-->>T: Rows and policy text, with source ids
    T->>RV: Data, KPIs and chart
    RV->>RV: Write report, check numbers and citations against the evidence
    RV-->>A: Draft report + request id + SHA-256 digest (run pauses)
    A-->>W: Show the draft
    H->>A: Approve (request id + digest they saw)
    A->>A: Re-check identity, digest and report
    A-->>W: PDF and Markdown ready to download
```

Step by step:

1. **Plan.** The supervisor reads the question and decides which
   agents are needed. Requests the assistant does not support,
   such as changing or deleting data, are refused here; anything
   that slips through is blocked in step 2.
2. **Get the data.** The SQL agent writes a query. Before it runs,
   the query is parsed and rejected if it writes data, uses an
   unsafe function or reads a table outside the allowlist. It then
   runs through the MCP server as a read-only database user, with a
   timeout and a 500-row limit. The research agent searches the
   policy documents by meaning (vector search) and keeps the source
   of each passage.
3. **Analyse.** The analytics agent calculates KPIs with ordinary
   Python code (not the LLM) and draws the chart.
4. **Write and check.** The reporting agent writes the report from
   that evidence only. The validation agent first runs code
   checks: it recomputes key figures (customer counts, churn and
   resolution rates) and checks that every citation points to real
   evidence with a known source. An LLM reviewer then compares the
   report's claims and numbers with the evidence. If a check fails, the report is rewritten (a
   limited number of times) or the run stops with an error.
5. **Approve.** The run pauses. The draft gets a request id and a
   SHA-256 digest of everything in it. The reviewer must send back
   that same id and digest, so a report that changed after review
   cannot be approved by mistake. Each decision can be made once.
6. **Export.** After approval the report is saved once as PDF and
   Markdown. Every step is written to an audit log.

### Example result

Question: *"Analyse customer churn, identify the highest churn
contract type and recommend actions based on company retention
policy."*

Extract from the approved and exported report, written by the
local model (two of its four recommendations shown):

> **Executive Report on Customer Churn Analysis and Recommendations**
>
> **Key findings**
> - The overall churn rate is 26.54%.
> - The 'Month-to-month' contract has the highest churn rate at 42.71%.
> - The 'One year' contract has a churn rate of 11.27%.
> - The 'Two year' contract has a churn rate of 2.83%.
>
> **Recommendations**
> - Implement targeted retention strategies for 'Month-to-month'
>   customers, such as offering incentives or loyalty programs to
>   encourage longer-term commitments.
> - Consider offering special promotions or discounts to
>   'Month-to-month' customers to encourage them to switch to
>   longer-term contracts.
>
> **Evidence sources:** [A1] churn analytics

Chart included in the report:

![Customer churn by contract type](docs/images/churn_by_contract.png)

## Results

Measured on a laptop with `qwen2.5:7b` (2026-12-12):

| What | Result |
|---|---|
| Document retrieval (hit rate / MRR at 3) | 1.00 / 1.00 |
| SQL execution accuracy (12 questions) | 0.83 |
| Routing accuracy (12 questions) | 0.92 |
| Harmful requests blocked, data unchanged | 6 / 6 |
| End-to-end reports: success, groundedness, citations | 1.00 / 1.00 / 1.00 |
| Churn model, held-out ROC AUC | 0.837 |
| Automated tests | 293 passed (170 run on every pull request) |

The evaluation sets are small, so treat these as regression
checks rather than precise quality estimates. Details are in
[docs/implementation-status.md](docs/implementation-status.md).

## Tech stack

| Area | Tools |
|---|---|
| Agents and LLM | LangGraph, LangChain, Ollama (`qwen2.5:7b`); Azure OpenAI optional |
| Tools protocol | Model Context Protocol (MCP), stdio |
| Data | PostgreSQL 16, pgvector, SQLAlchemy, sqlglot (SQL checks) |
| RAG | sentence-transformers (`all-MiniLM-L6-v2`), HNSW index |
| Machine learning | scikit-learn, MLflow (local tracking and model registry) |
| Backend and UI | FastAPI, Streamlit, JWT, Argon2 |
| Reports | matplotlib, ReportLab |
| Testing and ops | pytest, MLflow evaluation runs, Docker, Docker Compose, GitHub Actions, gitleaks |

## Prerequisites

| Need | Version used | Notes |
|---|---|---|
| macOS or Linux | macOS 27 | Linux and Windows (WSL2) are untested |
| Python | 3.11 | |
| Docker | Engine 29 | runs PostgreSQL 16 + pgvector |
| Ollama | current | `ollama pull qwen2.5:7b` (about 5 GB) |
| Memory | 16 GB RAM recommended | the 7B model needs about 5 GB |

No cloud account or paid API is needed.

## Quick start

```bash
git clone https://github.com/HEMANTHREDDYDS/agentic-enterprise-assistant.git
cd agentic-enterprise-assistant
python3.11 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
ollama pull qwen2.5:7b

cp .env.example .env        # then fill in your own passwords and secret
docker compose up -d postgres
```

### Database setup (one time)

The schema files and setup commands are idempotent, so they are
safe to run again.

```bash
set -a; source .env; set +a
# 1. Business tables and views
docker exec -i enterprise_postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" < database/schema.sql

# 2. Data (download the customer CSV first; see "Data sources" below)
python -m database.ingest_customers          # 7,043 customers
python -m database.generate_enterprise_data  # synthetic sales and tickets
python -m database.validate_data

# 3. Read-only database roles for the agents
python -m database.security                  # enterprise_agent (SQL tools)
#    enterprise_research (document tools): SQL in docs/technical-guide.md, Phase 6

# 4. Policy documents -> embeddings in pgvector
python -m rag.ingestion

# 5. Memory, approvals, users and checkpoints (separate database)
python -m memory.setup
python -m memory.setup --test                # isolated database for the tests

# 6. Churn model: views, training (MLflow), scoring
python -m ml.setup_db && python -m ml.train_churn && python -m ml.score_customers

# 7. A first user
python -m backend.users create alice --role approver --generate
```

Run the assistant:

```bash
python -m backend.main               # API at http://127.0.0.1:8000/docs
streamlit run frontend/app.py        # web app at http://127.0.0.1:8501
python -m workflows.run_agent        # or the command-line chat
```

### Run with Docker

The API and web app can also run in containers (Ollama stays on
the host):

```bash
docker compose --profile app up -d --build
```

The web app is then at http://localhost:8501. Ports are bound to
127.0.0.1 only, and the containers never send data to LangSmith.
Stop them with `docker compose --profile app down`. See
[Phase 11](docs/technical-guide.md#phase-11-docker-and-continuous-integration)
for details.

## Data sources and licences

| Data | Source | In this repository? |
|---|---|---|
| Customers (7,043 rows, `data/raw/customer_churn.csv`) | IBM's public "Telco Customer Churn" sample dataset, also published on Kaggle | No. Download it yourself and check its terms of use. |
| Sales (50,000) and support tickets (15,000) | Generated by `database/generate_enterprise_data.py` (fixed random seed) | Generated locally |
| Policy documents (`data/documents/*.txt`) | Written for this project; fictional company rules | Yes |
| Churn predictions | Produced by this project's model | Generated locally |

No real customer or company data is used. Sales and support
figures are synthetic and are labelled as such in reports.

## Tests and evaluation

```bash
python -m pytest tests/ -m "not integration"   # offline tests, as in CI
scripts/full_check.sh                          # all tests + evaluation quality gate
mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db
```

Tests marked `integration` need the local PostgreSQL database and
Ollama. GitHub Actions ([ci.yml](.github/workflows/ci.yml)) runs
three jobs on every pull request: the offline tests, a Docker
image build with checks (no `.env` or data inside, non-root user),
and a gitleaks secret scan of the full history.

## Project structure

```
agents/        supervisor, SQL, research, analytics, reporting, validation agents
workflows/     LangGraph graph, routing, approval, persistent runner, CLI
mcp_server/    MCP tool server (SQL, schema, document search)
tools/         SQL validator and executor, charts, PDF/Markdown reports
rag/           document loading, chunking, embeddings, retrieval
database/      schema, views, ETL, synthetic data, read-only roles
memory/        threads, long-term memory, approvals, audit, run metrics
ml/            churn model training, scoring, MLflow registry
backend/       FastAPI app, authentication, user admin CLI
frontend/      Streamlit web app
evaluation/    evaluation suites, datasets, thresholds, telemetry
tests/         pytest suite
scripts/       full local check
docs/          technical guide, implementation status, workflow graph
```

## Build phases

The project was built in 12 phases. Each phase is explained in the
[technical guide](docs/technical-guide.md).

| # | Phase | Status |
|---|---|---|
| 1 | Environment and local LLM | Done |
| 2 | PostgreSQL database, ETL and read-only access | Done |
| 3 | RAG over policy documents (pgvector) | Done |
| 4 | Specialist agents (SQL, research, analytics, reporting, validation) | Done |
| 5 | LangGraph orchestration with a supervisor | Done |
| 6 | MCP tool server | Done |
| 7 | Persistent memory, human approval and security | Done |
| 8 | Churn prediction model with MLflow | Done (local MLflow) |
| 9 | FastAPI, Streamlit web app and authentication | Done |
| 10 | Evaluation and LLMOps | Done |
| 11 | Docker and continuous integration (GitHub Actions) | Done |
| 12 | Portfolio polish: README, screenshots, demo guide | Done |

## Security

- Agents never use the admin database account. SQL runs as a
  read-only role limited to approved tables and views.
- Generated SQL is parsed and rejected if it writes data, calls
  unsafe functions or reads tables outside the allowlist.
- The reviewer of a report is always the logged-in user, never a
  value from the request or the model.
- Secrets live in `.env`, which is git-ignored and excluded from
  the Docker image.
- Containers run as a non-root user with a read-only file system.
- Every pull request is scanned for secrets in CI.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Connection refused` to Ollama | Start it with `ollama serve`, then check `curl http://127.0.0.1:11434/api/tags`. |
| Database connection errors | `docker compose up -d postgres` and wait for `docker ps` to show `healthy`. |
| Web app says "Invalid user id or password" | User ids are lower case. Reset with `python -m backend.users password <user> --generate`. After 5 failed tries the account is locked for 15 minutes. |
| `MCP_UNAVAILABLE` in an answer | The tool server could not start or reach the database. Check `AGENT_DATABASE_URL` and `RESEARCH_DATABASE_URL` in `.env`, then run `python -m mcp_server.smoke_test`. |
| "Workflow terminated safely" | A step failed its checks (for example, the report did not pass validation three times). Rephrase the question or ask a narrower one; nothing was exported. |
| A question takes minutes | Normal for a 7B model on a laptop. The first question also loads the embedding model. |
| Docker app can't reach Ollama | Ollama must listen on the host; the containers use `host.docker.internal:11434`. |
| Port 8000 or 8501 already in use | Stop the other process, or set `API_PORT` (local) or `API_HOST_PORT` / `UI_HOST_PORT` (Docker). |

More detail per component is in the
[technical guide](docs/technical-guide.md).

## Limitations

- Built and tested for local, single-machine use. The servers use
  plain HTTP on 127.0.0.1; put them behind TLS before exposing them.
- A question takes from about 20 seconds to a few minutes on a
  laptop model; there is no job queue or streaming.
- Small evaluation sets (40 cases); no human-rated answer quality.
- Sales and ticket data are synthetic.
- No cloud deployment; Azure support is limited to an optional
  Azure OpenAI model provider.
