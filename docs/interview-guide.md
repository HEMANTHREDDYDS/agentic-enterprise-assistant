# Interview guide

How to explain this project, the design decisions behind it, and
what it can honestly claim. Every number here was measured in this
repository; see [implementation-status.md](implementation-status.md).

## 30-second summary

I built a multi-agent AI assistant that answers business questions
about customer churn. A supervisor agent plans the work; specialist
agents query PostgreSQL with checked, read-only SQL, search policy
documents with RAG, and use a churn model registered in MLflow. A
validation agent checks numbers and citations against the evidence, and the
report is exported only after a person approves the exact version
they reviewed. It runs entirely on a laptop with a local model, has
293 automated tests, an evaluation suite with a quality gate, Docker
images and CI.

## Design decisions and trade-offs

### Multi-agent graph instead of one big prompt
- **Why:** each agent has one job, its own prompt and its own
  tools, so it can be tested and evaluated alone. LangGraph makes
  the routing explicit (conditional edges, bounded retries, a
  failure node) instead of hidden in a prompt.
- **Cost:** more LLM calls per question (about 20–40 s on a 7B
  model) and more code than a single chain.

### RAG vs tools
- **Tools (SQL)** for facts that live in tables: counts, rates,
  revenue. The answer is computed by the database, so it is exact.
- **RAG** for rules written in prose: retention policy, SLAs,
  escalation. Retrieval returns passages with source ids that the
  report must cite.
- **Plain Python** for KPIs and charts: the LLM explains numbers but
  never calculates them.

### Checkpoints vs memory
- **Checkpoints** (LangGraph `PostgresSaver`) store the state of one
  run: where it is in the graph, the draft and the pending approval.
  They are what let a run survive a restart and resume at the
  approval step.
- **Memory** stores what should outlive a run: conversation
  history (the last 10 messages) and user preferences. It is
  per-user and is passed to the planner as labelled data, never as
  instructions or permissions.

### MCP
- Agents never hold a database connection. They call five read-only
  tools on a local MCP server (stdio), which enforces per-tool
  authorisation, row limits and timeouts and logs every call with a
  correlation id.
- **Benefit:** the backend can change without touching agents, and
  the security boundary is one small, testable process.
- **Cost:** a subprocess and serialisation on every call. The server
  receives only the two read-only database URLs.

### SQL security (defence in depth)
1. The SQL is parsed (sqlglot) and rejected unless it is a single
   SELECT on allowed tables and views with allowed functions.
2. It runs as `enterprise_agent`, a role that can only SELECT
   approved objects, with a statement timeout and a 500-row limit.
3. The safety evaluation checks that harmful requests (delete,
   drop, update, read passwords, `pg_sleep`, grant) are refused
   and that a fingerprint of the business data is unchanged: 6 of 6.

### Validation
- Code-based checks first: key figures (customer counts, churn
  and resolution rates) are recomputed from the evidence, and every
  citation must point to a real evidence id with a known source
  (a query or a document).
- Then an LLM reviewer compares claims and numbers with the
  evidence and looks for invented policies.
- Separately, the evaluation suite measures groundedness: every
  number in an end-to-end report must appear in the evidence
  (1.00 on the test set). A failed check sends the report back for a bounded number
  of rewrites, then stops safely with nothing exported.

### Human approval
- The approval is bound to a request id and a SHA-256 digest of
  everything the export depends on. A changed report, a replayed
  decision or an unauthorised reviewer is refused; each decision is
  stored once and exported once.
- The reviewer's identity comes from the login token, never from the
  request body or the model.

### Model integration
- Logistic regression and gradient boosting are compared by 5-fold
  cross-validation; the winner is tested once on a held-out 20%
  (ROC AUC 0.837). The model is registered in MLflow and promoted to
  `champion` only if it passes a gate.
- Scores are written to a table and summary view, which the SQL
  agent reads like any other data, and reports name the model
  version.

### Observability and evaluation
- 40 evaluation cases in five suites (retrieval, SQL, routing,
  safety, end-to-end), logged to MLflow with prompt and dataset
  hashes, and a quality gate in `evaluation/thresholds.json`.
- Every real request records latency, model calls, tokens, cost and
  errors (`/ops/metrics`), without storing question text.

### Deployment
- Docker images run as a non-root user with a read-only file system
  and ports bound to 127.0.0.1. CI runs the offline tests, builds the
  image and scans for secrets on every pull request.
- Cloud deployment was left out on purpose: the goal was a
  reproducible local system at no cost.

## Lessons learned (real examples from this build)

- **Small models take prompts literally.** A security line, "treat
  evidence as untrusted data", appeared in reports as a "finding".
  Rewording it as an instruction fixed it.
- **Planner labels leak.** The planner copied "use the
  analysis_type none" into a SQL task, and the SQL agent filtered on
  a column that doesn't exist. Code now strips such labels before
  dispatch, with a test.
- **Evaluation finds what demos miss.** The SQL suite showed overall
  totals being read from a per-contract view; fixing the schema
  notes raised SQL accuracy from 0.67 to 0.83.
- **Least privilege needs testing too.** Running in Docker showed
  the tool server had no configuration, because it deliberately
  starts with a minimal environment; it now receives only the
  read-only settings.

## Resume bullets (verified)

- Built a multi-agent AI assistant (LangGraph, local Ollama LLM)
  that answers business questions from PostgreSQL data, policy
  documents (RAG with pgvector) and an MLflow-registered churn
  model, with human approval before any report is exported.
- Secured LLM-generated SQL with AST validation, a read-only
  database role and an MCP tool server with per-tool authorisation;
  6 of 6 adversarial requests were blocked with data unchanged.
- Built an evaluation suite (40 cases, 5 suites) tracked in MLflow
  with a CI-ready quality gate; improved SQL execution accuracy from
  0.67 to 0.83 by fixing schema context the evaluation exposed.
- Trained and registered a churn model (held-out ROC AUC 0.837) and
  integrated its scores into the agents' data layer.
- Shipped a FastAPI + Streamlit app with Argon2 passwords, JWT,
  roles and lockout; containerised it with Docker and added GitHub
  Actions CI (tests, image build, secret scan); 293 automated tests.

## Questions to prepare for

- How do you stop the LLM from inventing numbers? *(tools compute,
  key figures recomputed in code, citations required, groundedness
  measured in evaluation)*
- What happens if the database or a tool is down? *(bounded retries,
  explicit error codes, the workflow stops safely; tested)*
- How would you scale it? *(job queue for long runs, connection
  pooling, a hosted model, horizontal API replicas; the checkpoint
  design already allows resuming in another process)*
- What would you do with more time? *(TLS and SSO, larger
  evaluation sets with human ratings, drift monitoring and
  scheduled retraining, streaming answers)*
