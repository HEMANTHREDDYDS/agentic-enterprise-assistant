-- Phase 7 memory schema (database: enterprise_memory).
-- Applied by memory/setup.py as the admin role.
-- Idempotent: safe to run again.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS memory;


-- One conversation per thread. thread_id is also the
-- LangGraph checkpoint thread id.
CREATE TABLE IF NOT EXISTS memory.conversation_threads (

    thread_id UUID PRIMARY KEY,

    user_id TEXT NOT NULL
        CHECK (length(user_id) BETWEEN 1 AND 128),

    title TEXT NOT NULL DEFAULT ''
        CHECK (length(title) <= 200),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()

);

CREATE INDEX IF NOT EXISTS idx_threads_user
ON memory.conversation_threads (user_id, updated_at DESC);


-- Short-term history.
CREATE TABLE IF NOT EXISTS memory.conversation_messages (

    message_id BIGSERIAL PRIMARY KEY,

    thread_id UUID NOT NULL
        REFERENCES memory.conversation_threads (thread_id),

    user_id TEXT NOT NULL,

    role TEXT NOT NULL
        CHECK (role IN ('user', 'assistant')),

    content TEXT NOT NULL
        CHECK (length(content) <= 20000),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()

);

CREATE INDEX IF NOT EXISTS idx_messages_thread
ON memory.conversation_messages (thread_id, message_id DESC);


-- Long-term memory: explicitly saved, user-scoped.
CREATE TABLE IF NOT EXISTS memory.user_memories (

    memory_id UUID PRIMARY KEY,

    user_id TEXT NOT NULL,

    kind TEXT NOT NULL
        CHECK (kind IN ('preference', 'project_context')),

    content TEXT NOT NULL
        CHECK (length(content) BETWEEN 1 AND 2000),

    embedding VECTOR(384) NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()

);

CREATE INDEX IF NOT EXISTS idx_memories_user
ON memory.user_memories (user_id);


-- One decision per approval request. The primary key
-- makes a replayed decision fail. Insert-only for the
-- application role.
CREATE TABLE IF NOT EXISTS memory.approval_decisions (

    request_id UUID PRIMARY KEY,

    thread_id UUID NOT NULL
        REFERENCES memory.conversation_threads (thread_id),

    digest CHAR(64) NOT NULL,

    decision TEXT NOT NULL
        CHECK (decision IN ('approved', 'rejected')),

    reviewer_id TEXT NOT NULL,

    reason TEXT NOT NULL DEFAULT ''
        CHECK (length(reason) <= 1000),

    decided_at TIMESTAMPTZ NOT NULL DEFAULT now()

);


-- At most one export per approved request.
CREATE TABLE IF NOT EXISTS memory.report_exports (

    request_id UUID PRIMARY KEY
        REFERENCES memory.approval_decisions (request_id),

    thread_id UUID NOT NULL,

    digest CHAR(64) NOT NULL,

    markdown_path TEXT NOT NULL,

    pdf_path TEXT NOT NULL,

    exported_at TIMESTAMPTZ NOT NULL DEFAULT now()

);


-- Append-only audit trail: identifiers, decisions and
-- outcomes. Never report text, prompts or secrets.
CREATE TABLE IF NOT EXISTS memory.audit_logs (

    audit_id BIGSERIAL PRIMARY KEY,

    event_time TIMESTAMPTZ NOT NULL DEFAULT now(),

    event_type TEXT NOT NULL,

    user_id TEXT,

    thread_id UUID,

    request_id UUID,

    outcome TEXT NOT NULL,

    details JSONB NOT NULL DEFAULT '{}'::jsonb

);

CREATE INDEX IF NOT EXISTS idx_audit_thread
ON memory.audit_logs (thread_id, event_time);

CREATE INDEX IF NOT EXISTS idx_audit_time
ON memory.audit_logs (event_time);


-- Phase 9: application users. Created and changed only by
-- the administrator CLI (python -m backend.users). The
-- application role may read users and update only the
-- login bookkeeping columns.
CREATE TABLE IF NOT EXISTS memory.app_users (

    user_id TEXT PRIMARY KEY
        CHECK (user_id ~ '^[A-Za-z0-9_.@-]{1,128}$'),

    password_hash TEXT NOT NULL,

    role TEXT NOT NULL
        CHECK (role IN ('analyst', 'approver')),

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    failed_logins INTEGER NOT NULL DEFAULT 0,

    locked_until TIMESTAMPTZ,

    password_changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    last_login_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()

);


-- Phase 10: one row per graph run (ask, approval resume,
-- recovery): timing, model calls, tokens and cost. No
-- question or report text.
CREATE TABLE IF NOT EXISTS memory.run_metrics (

    metric_id BIGSERIAL PRIMARY KEY,

    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    kind TEXT NOT NULL CHECK (kind IN ('ask', 'resume', 'recover')),

    user_id TEXT NOT NULL,

    thread_id UUID NOT NULL,

    status TEXT NOT NULL,

    duration_ms INTEGER NOT NULL,

    llm_calls INTEGER NOT NULL,

    llm_errors INTEGER NOT NULL,

    input_tokens INTEGER NOT NULL,

    output_tokens INTEGER NOT NULL,

    cost_usd NUMERIC(12, 6) NOT NULL,

    tool_errors INTEGER NOT NULL

);

CREATE INDEX IF NOT EXISTS idx_run_metrics_time
ON memory.run_metrics (recorded_at);
