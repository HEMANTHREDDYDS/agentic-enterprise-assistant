# Implementation status

Last updated: 2026-12-12, branch `phase-7-memory-approval`.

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
| Test suite | `python -m pytest tests/`: **194 passed**, 0 failed, 0 skipped (2026-12-12) |

## Summary

| Phase | Status | Evidence |
|---|---|---|
| 1 Environment and LLM | complete | `test_llm.py`, `test_tool_calling.py` pass against local Ollama |
| 2 PostgreSQL and data | complete (partially re-verified) | 7,043 customers, 26.54% churn via `v_churn_summary`; `test_database_security.py` passes; ETL rerun safety not re-run on 2026-12-12 |
| 3 RAG and pgvector | complete (partially re-verified) | `test_rag.py`, `test_embeddings.py`; `evaluation/rag_evaluation.py`: Hit Rate@3 1.0, MRR 1.0 on 6 questions; duplicate-ingestion check not re-run |
| 4 Specialist agents | complete | `test_sql_agent.py`, `test_analytics_agent.py`, `test_validation_agent.py` |
| 5 LangGraph orchestration | complete | `test_graph.py`, `test_supervisor.py` |
| 6 MCP integration | complete | 105 tests (`test_mcp_*`); graph tool calls traced to MCP server log by correlation id |
| 7 Memory, approval, security | complete for local single-user scope | 43 tests (`test_phase7_memory_approval.py`, `test_approval_unit.py`) plus live two-process CLI run; **not production-ready** (development identity only) |
| 8 Databricks and MLflow | not started | `churn_predictions` table exists and is empty |
| 9 FastAPI and Streamlit | not started | `backend/` has only `__init__.py`; `frontend/` is empty |
| 10 Evaluation and LLMOps | partial | retrieval evaluation only (`evaluation/rag_evaluation.py`) |
| 11 Docker, Azure, CI/CD | partial | Postgres via docker-compose; `.github/` exists, CI not verified; no app containers |
| 12 Portfolio | not started | README per phase only |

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

## Next action

Phase 8 (Databricks and MLflow) needs the details of your churn and
sentiment projects: model names and versions, signatures, whether a
serving endpoint exists, or exported prediction files. Without them,
only a clearly labelled fixture mode can be built.
