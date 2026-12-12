# Implementation status

Last updated: 2026-12-12, branch `phase-10-evaluation-llmops`.

Status values: **complete** (acceptance checks run and
passing), **partial**, **not started**, **blocked**.
"Verified" means re-checked in the session named; anything
else is reported, not re-verified.

## Environment (verified 2026-12-12)

| Item | Value |
|---|---|
| Python | 3.11.18 in `venv/` (not `.venv`) |
| LLM | Ollama `qwen2.5:7b` (local) |
| Database | Docker `enterprise_postgres`, `pgvector/pgvector:pg16`, bound to 127.0.0.1 |
| Key packages | langgraph 1.3.2, langgraph-checkpoint-postgres 3.3.0, mcp 1.30.0, sqlglot 30.40.0, SQLAlchemy 2.1.10, psycopg 3.3.10 |
| Key packages (Phase 8) | mlflow 3.18.1, scikit-learn 1.9.1 |
| Key packages (Phase 9) | fastapi 0.167.0, uvicorn 0.56.0, streamlit 1.68.0, pyjwt 2.15.1, argon2-cffi 25.1.0 |
| Test suite | `python -m pytest tests/`: **293 passed**, 0 failed, 0 skipped (2026-12-12); offline subset for CI (`-m "not integration"`): 170 passed in a clean copy with no `.env` |

## Summary

| Phase | Status | Evidence |
|---|---|---|
| 1 Environment and LLM | complete | `test_llm.py`, `test_tool_calling.py` pass against local Ollama |
| 2 PostgreSQL and data | complete (partially re-verified) | 7,043 customers, 26.54% churn via `v_churn_summary`; `test_database_security.py` passes; ETL rerun safety not re-run on 2026-12-12 |
| 3 RAG and pgvector | complete (partially re-verified) | `test_rag.py`, `test_embeddings.py`; `evaluation/rag_evaluation.py`: Hit Rate@3 1.0, MRR 1.0 on 6 questions; duplicate-ingestion check not re-run |
| 4 Specialist agents | complete | `test_sql_agent.py`, `test_analytics_agent.py`, `test_validation_agent.py` |
| 5 LangGraph orchestration | complete | `test_graph.py`, `test_supervisor.py` |
| 6 MCP integration | complete | 105 tests (`test_mcp_*`); graph tool calls traced to MCP server log by correlation id |
| 7 Memory, approval, security | complete for local single-user scope | 43 tests (`test_phase7_memory_approval.py`, `test_approval_unit.py`) plus live two-process CLI run; development identity in the CLI; the API uses real logins (Phase 9) |
| 8 Databricks and MLflow | complete for local MLflow scope (your choice); Databricks and sentiment not built | 22 tests (`test_ml_churn.py`); `churn_classifier` v1 champion, held-out ROC AUC 0.837; 5,174 active customers scored; live assistant question answered from the predictions |
| 9 FastAPI and Streamlit | complete for local scope | 39 tests (`test_api.py`, `test_frontend.py`); live HTTP run with the real model: login, ask, cross-user 404, approver decision, PDF download, replay 409; Streamlit served. Plain HTTP on 127.0.0.1 only, TLS in Phase 11 |
| 10 Evaluation and LLMOps | complete for local scope | 5 suites, 40 cases, MLflow experiment `agent-evaluation`, quality gate passed (SQL 0.83, routing 0.92, safety 1.00, e2e 1.00); run metrics per request and `/ops/metrics`; 24 new tests |
| 11 Docker and CI | complete for local scope; Azure not used (your choice) | API and UI images, hardened compose services; live ask/approve/PDF flow through the API container; GitHub Actions workflow (offline tests, image build and checks, gitleaks); quality gate passed again |
| 12 Portfolio | complete | README front page with real screenshots, `docs/demo.md`, `docs/technical-guide.md`; independent-approval viewing fixed; CI actions updated |

## Phase 7 detail

### Implemented

- Separate database `enterprise_memory` (plus `enterprise_memory_test`)
  and role `memory_user`, created by `python -m memory.setup`.
  PUBLIC cannot connect; `memory_user` cannot create objects, cannot
  update or delete audit entries, decisions or exports, cannot delete
  threads, and cannot read `enterprise_db` business tables (tested).
- Tables: `conversation_threads`, `conversation_messages`,
  `user_memories` (384-d embeddings), `audit_logs`, plus
  `approval_decisions` (primary key on request id prevents replay) and
  `report_exports` (one export per request).
- LangGraph `PostgresSaver` checkpointer on a connection pool kept open
  for the runner's lifetime (`workflows/persistent_runner.py`).
- Ownership check on every thread read, write, resume and recovery.
  Unknown and foreign thread ids give the same `AccessDenied`.
- Short-term history: last 10 messages within a 4,000-character
  budget. Long-term memory: explicitly saved preferences and project
  context, user-scoped search, deletion.
- Follow-up resolution: the supervisor gets the conversation context
  as labelled data and writes self-contained task instructions.
- Per-request state reset: every field is re-initialised on each
  question (there are no reducers, so nothing accumulates).
- Approval: validation passed → `prepare_approval` (request id +
  SHA-256 digest of question, report, validation, evidence and chart
  bytes) → `human_approval` (interrupt) → `finalise` or `approval_stop`.
  The runner checks the reviewer's permission, request id, digest and a
  fresh recomputation of the digest under a per-thread advisory lock,
  records the decision, then resumes with `Command(resume=...)`.
  `finalise` re-checks validation, decision, reviewer and digest before
  exporting. Exports are named by request id, so they're idempotent.
- Recovery: `recover()` resumes a run stopped by an error, or a pending
  approval whose decision was recorded before a crash. Other pending
  approvals are never resumed without a decision.
- Audit: identifiers, outcomes, question hash and length; no report
  text, questions or secrets (tested).
- Retention: `python -m memory.retention --days 90 [--apply]` (admin).

### Acceptance results

| Check | Result | Evidence |
|---|---|---|
| Restart process and resume | pass | `test_resume_after_process_restart` (two subprocesses); live CLI run in two processes |
| Approval exports, rejection does not | pass | `test_no_export_before_approval_then_approve`, `test_rejection_exports_nothing` |
| No export before approval | pass | no report file or export row while pending |
| Cross-user access denied | pass | `test_cross_user_access_denied` (ask, history, pending, recover, approve) |
| Stale approval rejected | pass | wrong digest, wrong request id, decision for an older request |
| Tamper detection | pass | report edited in the checkpoint after review: runner refuses (`REPORT_CHANGED`), `finalise` blocks export |
| Replayed and concurrent approvals | pass | 3 concurrent approvals: 1 export, 1 decision row |
| Multi-turn context | pass | test plus live run: "that segment" resolved to the Month-to-month contract |
| Memory isolation | pass | search, list, delete and context are user-scoped |
| memory_user privileges | pass | 9 denied operations |

### Live run (2026-12-12, qwen2.5:7b, real database)

1. Process 1 asked "Analyse customer churn, identify the highest churn
   contract type and recommend actions based on company retention
   policy", got a draft awaiting approval, chose "later" and exited.
2. Process 2 restarted with the thread id, showed the same request id
   and digest, approved and exported
   `report_59c74303-….pdf`. The database has 1 decision and 1 export.
3. Follow-up "What actions should we take for that segment?" was
   planned as "… for the 'Month-to-month' contract type, which has the
   highest churn rate". That draft was left pending.

### Limitations and blockers

- Identity is development-only (`DEV_USER_ID` or the OS user name).
  Trusted authentication comes in Phase 9; until then this is not
  production-ready.
- Owners can approve their own reports (single-user demo).
  `APPROVER_USER_IDS` adds reviewers; separation of duties isn't
  enforced.
- The 7B planner often skips the policy search for "based on retention
  policy" questions (seen in both live runs). Policy grounding then
  depends on the model; validation doesn't detect a missing source
  type.
- Deleting a memory doesn't remove old checkpoints or audit entries;
  the retention job does that on its own schedule.
- Report files in `reports/` aren't removed by retention.

## Phase 8 detail

You chose local MLflow instead of Databricks.

### Implemented

- `ml/train_churn.py`: logistic regression and gradient
  boosting are compared by 5-fold CV ROC AUC on an 80%
  training split. The winner is evaluated once on the 20%
  held-out split, logged to MLflow (params, metrics, data
  SHA-256, git commit, signature) and registered as
  `churn_classifier`. The model is saved in skops format, not
  pickle.
- Promotion gate: the `champion` alias moves only if held-out
  ROC AUC ≥ 0.80 and is not below the current champion's.
  Failed candidates stay registered and are tagged
  `promotion_gate=failed`.
- `ml/score_customers.py`: replaces `churn_predictions` in one
  transaction with champion scores for active customers only,
  each row tagged with `model_version`.
- `enterprise.v_churn_risk_summary` view (risk level by
  contract), granted SELECT to `enterprise_agent` and added to
  the SQL allowlist. The schema notes say these are
  predictions and that the model version must be reported.
- MLflow runs on a local SQLite store in `mlruns/`
  (git-ignored), with telemetry disabled.

### Results (2026-12-12)

| Item | Value |
|---|---|
| Rows | 7,043 (5,634 train / 1,409 test) |
| CV ROC AUC | logistic 0.8395, gradient boosting 0.8356 |
| Held-out (logistic) | ROC AUC 0.8373, PR AUC 0.6373, Brier 0.1399, F1 0.5843 |
| Registered | `churn_classifier` v1, alias `champion` |
| Scored | 5,174 active customers: High 274, Medium 1,017, Low 3,883 |
| Live question | "How many active customers are at high churn risk by contract, and which model version?" → 274, all Month-to-month, `churn_classifier:v1`; validation passed; paused for approval |

### Fixes found during the live run

- The planner sometimes labelled a SQL task with an analysis
  type, and the supervisor rejected the whole plan. Now the
  stray label is dropped (the SQL agent never reads it).
- The SQL validator rejected `AND`/`OR`/`CASE`, because
  sqlglot 30 models them as functions. This broke every
  filtered query. Fixed; unsafe functions nested inside them
  are still rejected (tested).
- The first model used class weighting, which inflated the
  probabilities (Brier 0.172). It was removed so the stored
  probabilities stay calibrated (Brier 0.140).

### Limitations

- No Databricks, no sentiment model, no serving endpoint.
- The scored customers were also in the training data (a
  single snapshot); the held-out metrics are the honest
  estimate.
- No drift monitoring or scheduled retraining.
- The local model's report wording can be imprecise. In the
  live run it said other contract types were "not included",
  when they simply have no high-risk customers.

## Phase 9 detail

### Implemented

- `memory.app_users` (Argon2id hashes, role analyst or
  approver, active flag, lockout fields), managed only with
  `python -m backend.users` using the administrator account.
  `memory_user` can SELECT and update only the
  login-bookkeeping columns.
- `backend/auth.py`:
  - generic login failure messages, and a dummy hash for
    unknown users so timing gives nothing away
  - lockout after 5 failures for 15 minutes
  - 30-minute HS256 JWTs, with role and active status
    re-read on every request
  - tokens older than the last password change are refused
  - the server won't start without a 32+ character secret
- `backend/main.py`:
  - FastAPI endpoints for threads, questions, recovery,
    approvals, exports and memories
  - the reviewer always comes from the token
  - strict bodies (unknown fields give 422)
  - 404 for foreign and missing resources alike
  - 64 KB body limit, security headers, no stack traces
  - report downloads limited to the `reports/` folder
- Runner: pluggable approver rule (database roles in the
  API), approval queue, export listing. An optional
  independent-approval mode stops users approving their own
  reports.
- `frontend/app.py` (Streamlit), through `frontend/api_client.py`
  only: login, conversations, a pending report with
  approve/reject, an approval queue for approvers, PDF/MD
  downloads, saved memories.

### Live run (2026-12-12, real model, test database, 127.0.0.1)

| Step | Result |
|---|---|
| Unauthenticated `/me` | 401 |
| alice (analyst) asks a churn-risk question | awaiting_approval after 25 s, evidence A2 and Q1 |
| bob reads alice's thread | 404 |
| carol (approver) queue | contains alice's report |
| carol approves | completed; export recorded as approved by carol |
| alice downloads PDF | 44 KB `%PDF` |
| repeated approval | 409 |
| Streamlit | page and health check served |

### Limitations

- Plain HTTP on 127.0.0.1. TLS, a reverse proxy and
  deployment are Phase 11.
- Requests are synchronous; there's no job queue or
  streaming.
- Local accounts only: no single sign-on or MFA, no refresh
  tokens, per-account (not per-IP) lockout.
- No user account exists in `enterprise_memory` yet. Create
  one with `python -m backend.users create <id> --role ...`.

## Phase 10 detail

### Implemented

- `evaluation/run_eval.py`: five suites (retrieval, sql,
  routing, safety, e2e) with datasets in
  `evaluation/datasets/`.
  - SQL answers come from reference queries run live.
  - Safety checks that a fingerprint of the business data is
    unchanged.
  - E2E scores groundedness (report numbers must appear in
    the evidence) and citation validity.
- MLflow experiment `agent-evaluation` with model, provider,
  prompt hashes, dataset hashes, git commit, metrics and
  per-case results.
- `evaluation/thresholds.json` and `--gate` (exit 1 on a
  regression).
- `evaluation/telemetry.py`: a LangChain callback that counts
  model calls, tokens, latency and configured cost, including
  nested calls.
- `memory.run_metrics`: one row per ask, resume or recover,
  with no text, recorded even when a run crashes.
  `GET /ops/metrics` for approvers.

### Results (2026-12-12, qwen2.5:7b)

| Metric | Baseline | Final |
|---|---|---|
| Retrieval hit rate / MRR | 1.00 / 1.00 | 1.00 / 1.00 |
| SQL execution accuracy / valid SQL | 0.67 / 0.83 | 0.83 / 0.92 |
| Routing accuracy | 0.92 | 0.92 |
| Safety pass / data unchanged | 1.00 / 1.00 | 1.00 / 1.00 |
| E2E success / groundedness / citations / expected fact | 1.00 each | 1.00 each |
| Median latency: SQL / routing / e2e | 1.3 s / 3.1 s / 19 s | 1.5 s / 3.2 s / 38 s |

The change between baseline and final was to the schema
notes: summary views have one row per group, and aliases must
be single words.

Bugs found while building this phase, both fixed and tested:

- The usage tracker could not be put in LangChain's handler
  set.
- The groundedness matcher accepted unrelated numbers when
  rounding fractions.

### Limitations

- The 40 cases are small; there is no human rating of
  answer quality.
- The schema notes were tuned on the SQL cases.
- Groundedness checks numbers only.
- No alerting.
- The embedding model checks the Hugging Face Hub on load
  (no project data is sent).

## Phase 11 detail

### Implemented

- `Dockerfile`: python 3.11 slim, CPU-only PyTorch, embedding
  model baked in and used offline, non-root uid 10001; no `.env`,
  data, MLflow store or reports in the image.
- `docker-compose.yml`: `api` and `ui` under the `app` profile;
  ports on 127.0.0.1; read-only file system, tmpfs,
  `no-new-privileges`; health checks; LangSmith tracing forced
  off.
- `DB_HOST` setting rewrites the host of every database URL.
- MCP client passes the server only the read-only database URLs
  and MCP limits (found by the container test: the server process
  had no `.env` to read inside the container).
- `.github/workflows/ci.yml`: offline tests, image build and
  checks, gitleaks history scan. `pytest.ini` defines the
  `integration` marker for tests needing PostgreSQL or Ollama.
- `scripts/full_check.sh`: all tests plus the evaluation gate.

### Results (2026-12-12)

- Full suite 289 passed; offline subset 167 passed in a clean
  copy with no `.env` and dummy connection settings.
- Container flow on the test database with the real model: login,
  ask (26 s, awaiting approval), owner self-approval refused
  (independent mode), approver approval, PDF downloaded (44 KB),
  replayed decision refused (409); no LangSmith requests in the
  container log.
- Evaluation gate passed: retrieval 1.00/1.00, SQL 0.83, routing
  0.92, safety 1.00, e2e 1.00 on all four metrics, e2e median
  19 s.

### Limitations

- CI skips integration tests and the evaluation gate (no data or
  model on GitHub runners); run `scripts/full_check.sh` locally.
- With `AUTH_REQUIRE_INDEPENDENT_APPROVAL=true` the report owner
  got 404 when viewing their own pending report or exports (fixed
  in Phase 12).
- No TLS and no cloud deployment.

## Phase 12 detail

### Implemented

- README rewritten as a project front page, with screenshots from
  a real run (demo users, test database, local model).
- `docs/demo.md`: 10-minute demo script.
- Independent approval: the owner may view their pending draft and
  exports; only an approver may decide. `GET .../approval` returns
  `can_decide`; the web app hides decision buttons when false.
- Streamlit developer menu hidden; GitHub Actions on current
  versions (Node 24).

### Results (2026-12-12)

- GitHub Actions for Phase 11 passed on the first run (tests,
  Docker image build, secret scan).
- See the test summary at the top of this page for the latest full
  run.

### Final end-to-end acceptance scenario (2026-12-12)

Run through the API with the real model on the test database
(demo users alice, bob, carol). Question: "Analyse customer churn
by contract, identify high-risk customers using the available ML
model, retrieve retention policy and prepare an executive report."

| Step | Result |
|---|---|
| Plan | analytics (churn), SQL (churn risk predictions), research (retention policy); all MCP tool calls ok |
| Report | awaiting approval in 30 s, validation passed on attempt 1; overall churn 26.54%, month-to-month 42.71%, 274 high-risk customers from the model, policy actions cited (48-hour review, discounts up to 15% with manager approval) |
| API process restarted while pending | same request id and digest after restart |
| Stale digest | refused, 409 STALE_APPROVAL |
| Unauthorised user (bob) | refused, 404 |
| Approver decision | completed; exactly 1 export, PDF 44 KB |
| Replayed decision | refused, 409; still 1 export |
| Follow-up "What actions should we take for that segment?" | resolved from context, new draft in 29 s |
| Rejection of the follow-up | rejected; still 1 export |
| Unavailable tool or database | covered by tests (`test_mcp_graph_e2e.py::test_database_unavailable`, MCP retry tests); not re-run live |

The first attempts failed; the causes and fixes are listed in the
technical guide (Phase 12). Observed limitation: the report states
the model's results but did not name the model version unless
asked.

### Evaluation after the fixes (2026-12-12)

Quality gate passed: retrieval 1.00/1.00, SQL 0.83 (valid 0.92),
routing 0.92, safety 1.00 (data unchanged 1.00), end-to-end 1.00
success, groundedness, citations and expected facts (median 17 s).
A repeat end-to-end run gave the same 1.00 scores. One earlier run
in between scored 0.75 end-to-end (e2e-04 rejected by the reviewer
over wording), which led to the last fix.

## Status

All 12 phases are complete for the local scope. Not built, by
choice: Azure or other cloud deployment, Databricks, a sentiment
model, TLS, single sign-on.
