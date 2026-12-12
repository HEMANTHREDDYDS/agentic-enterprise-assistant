"""Persistent, multi-turn runner with human approval.

- Graph state is checkpointed in PostgreSQL (PostgresSaver)
  under the conversation's thread id, so a thread survives a
  process restart and an interrupted approval can be resumed.
- Every call checks that the caller owns the thread (or, for
  approvals, is an allowed reviewer). Identities are passed in
  by the caller from a trusted source; this class never reads
  them from requests, model output or documents.
- Work on one thread is serialised with a PostgreSQL advisory
  lock, so concurrent or replayed approvals cannot both run.
- Each request starts from a fresh per-request state; only
  the conversation context carries over.
"""

import hashlib
from contextlib import contextmanager
from time import monotonic, perf_counter, sleep
from uuid import uuid4

from langgraph.types import Command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from config.settings import settings
from evaluation.telemetry import UsageTracker
from memory.audit import write_audit
from memory.connection import (
    create_checkpointer,
    create_memory_engine,
    memory_url
)
from memory.context_manager import build_context
from memory.conversation import ConversationStore
from memory.persistent_memory import MemoryStore
from memory.security import (
    AccessDenied,
    ApprovalError,
    can_approve,
    parse_thread_id,
    validate_user_id
)
from workflows.approval import DECISIONS, compute_digest
from workflows.graph import build_graph
from workflows.run_agent import initial_state


MAX_QUESTION_LENGTH = 4000

RECURSION_LIMIT = 60


def _sha(value: str) -> str:

    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


class EnterpriseRunner:

    def __init__(
        self,
        database_url: str | None = None,
        approver_check=None
    ):
        """approver_check(reviewer_id, owner_id) -> bool decides
        who may review a thread's report. The default allows
        the owner and APPROVER_USER_IDS (CLI); the API passes
        a check based on the authenticated user's role."""

        url = database_url or memory_url()

        self.approver_check = approver_check or can_approve

        self.engine = create_memory_engine(url)

        self.pool, self.checkpointer = create_checkpointer(url)

        self.graph = build_graph(checkpointer=self.checkpointer)

        self.conversations = ConversationStore(self.engine)

        self.memories = MemoryStore(self.engine)

    # lifecycle

    def close(self):

        self.pool.close()

        self.engine.dispose()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    # helpers

    @staticmethod
    def _config(thread_id: str) -> dict:

        return {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": RECURSION_LIMIT
        }

    def _audit(self, event_type, outcome, **fields):

        write_audit(self.engine, event_type, outcome, **fields)

    def _require_owner(self, user_id, thread_id, action) -> str:

        try:
            return self.conversations.require_owner(user_id, thread_id)
        except AccessDenied:
            self._audit(
                "access_denied",
                "denied",
                user_id=str(user_id)[:128],
                action=action
            )
            raise

    @contextmanager
    def _thread_lock(self, thread_id: str):
        """Session advisory lock for one thread."""

        connection = self.engine.connect()

        key = {"key": f"thread:{thread_id}"}

        deadline = monotonic() + settings.APPROVAL_LOCK_TIMEOUT_SECONDS

        try:

            while not connection.execute(
                text(
                    "SELECT pg_try_advisory_lock("
                    "hashtextextended(:key, 0))"
                ),
                key
            ).scalar():

                if monotonic() > deadline:
                    raise ApprovalError(
                        "THREAD_BUSY",
                        "Another request is running on this thread"
                    )

                sleep(0.05)

            connection.commit()

            yield

        finally:

            try:
                connection.execute(
                    text(
                        "SELECT pg_advisory_unlock("
                        "hashtextextended(:key, 0))"
                    ),
                    key
                )
                connection.commit()
                connection.close()
            except Exception:  # noqa: BLE001
                # Never return a connection that may still
                # hold the lock to the pool.
                connection.invalidate()

    def _invoke(self, kind, user_id, thread_id, payload) -> dict:
        """Run the graph and record timing, model calls and
        tokens in memory.run_metrics, also when the run fails."""

        tracker = UsageTracker()
        config = {**self._config(thread_id), "callbacks": [tracker]}
        start = perf_counter()
        result, status = None, "error"

        try:
            result = self.graph.invoke(payload, config)
            status = result.get("status") or "unknown"
            return result
        finally:
            self._record_metrics(
                kind, user_id, thread_id, status,
                int((perf_counter() - start) * 1000),
                tracker.summary(),
                len((result or {}).get("errors") or []),
            )

    def _record_metrics(self, kind, user_id, thread_id, status,
                        duration_ms, usage, tool_errors):

        try:
            with self.engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO memory.run_metrics
                            (kind, user_id, thread_id, status,
                             duration_ms, llm_calls, llm_errors,
                             input_tokens, output_tokens, cost_usd,
                             tool_errors)
                        VALUES
                            (:kind, :user_id, CAST(:thread_id AS UUID),
                             :status, :duration_ms, :llm_calls,
                             :llm_errors, :input_tokens,
                             :output_tokens, :cost_usd, :tool_errors)
                        """
                    ),
                    {
                        "kind": kind,
                        "user_id": user_id,
                        "thread_id": thread_id,
                        "status": str(status)[:50],
                        "duration_ms": duration_ms,
                        "llm_calls": usage["llm_calls"],
                        "llm_errors": usage["llm_errors"],
                        "input_tokens": usage["input_tokens"],
                        "output_tokens": usage["output_tokens"],
                        "cost_usd": usage["cost_usd"],
                        "tool_errors": tool_errors,
                    }
                )
        except Exception:  # noqa: BLE001
            # Monitoring must never break a user's request.
            pass

    def metrics_summary(self, days: int = 7) -> dict:
        """Aggregate run metrics for the last `days` days."""

        if not 1 <= days <= 365:
            raise ValueError("days must be between 1 and 365")

        with self.engine.connect() as connection:

            overall = connection.execute(
                text(
                    """
                    SELECT
                        COUNT(*) AS runs,
                        COUNT(*) FILTER (WHERE status = 'error') AS crashed,
                        COUNT(*) FILTER (
                            WHERE status IN ('awaiting_approval', 'completed', 'rejected')
                        ) AS succeeded,
                        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_ms) AS p50_ms,
                        PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms,
                        COALESCE(SUM(llm_calls), 0) AS llm_calls,
                        COALESCE(SUM(llm_errors), 0) AS llm_errors,
                        COALESCE(SUM(input_tokens), 0) AS input_tokens,
                        COALESCE(SUM(output_tokens), 0) AS output_tokens,
                        COALESCE(SUM(cost_usd), 0) AS cost_usd,
                        COALESCE(SUM(tool_errors), 0) AS tool_errors
                    FROM memory.run_metrics
                    WHERE recorded_at > now() - make_interval(days => :days)
                    """
                ),
                {"days": days}
            ).mappings().one()

            by_status = connection.execute(
                text(
                    """
                    SELECT kind, status, COUNT(*) AS runs
                    FROM memory.run_metrics
                    WHERE recorded_at > now() - make_interval(days => :days)
                    GROUP BY kind, status
                    ORDER BY kind, status
                    """
                ),
                {"days": days}
            ).mappings().all()

        runs = overall["runs"]

        return {
            "days": days,
            "runs": runs,
            "success_rate": (overall["succeeded"] / runs) if runs else None,
            "crashed_runs": overall["crashed"],
            "latency_p50_ms": overall["p50_ms"],
            "latency_p95_ms": overall["p95_ms"],
            "llm_calls": overall["llm_calls"],
            "llm_errors": overall["llm_errors"],
            "input_tokens": overall["input_tokens"],
            "output_tokens": overall["output_tokens"],
            "cost_usd": float(overall["cost_usd"]),
            "tool_errors": overall["tool_errors"],
            "by_status": [dict(row) for row in by_status],
        }

    def _snapshot(self, thread_id: str):

        return self.graph.get_state(self._config(thread_id))

    @staticmethod
    def _approval_interrupts(snapshot) -> list:

        found = list(getattr(snapshot, "interrupts", ()) or ())

        if not found:
            found = [
                item
                for task in snapshot.tasks
                for item in task.interrupts
            ]

        return [
            item.value
            for item in found
            if isinstance(item.value, dict)
            and item.value.get("type") == "report_approval"
        ]

    def thread_status(self, thread_id: str) -> str:
        """idle, awaiting_approval or needs_recovery.

        Only a real report_approval interrupt counts as
        awaiting approval; any other unfinished run needs the
        separate recovery path."""

        snapshot = self._snapshot(thread_id)

        if self._approval_interrupts(snapshot):
            return "awaiting_approval"

        if snapshot.next:
            return "needs_recovery"

        return "idle"

    def _view(self, thread_id: str, result: dict) -> dict:

        snapshot = self._snapshot(thread_id)

        pending = self._approval_interrupts(snapshot)

        return {

            "thread_id": thread_id,

            "status": result.get("status"),

            "final_answer": result.get("final_answer"),

            "plan": result.get("plan", []),

            "tool_calls": result.get("tool_calls", []),

            "errors": result.get("errors", []),

            "files": result.get("files", {}),

            "evidence_ids": sorted(result.get("evidence", {})),

            "pending_approval": pending[0] if pending else None

        }

    def _assistant_message(self, view: dict) -> str:

        pending = view["pending_approval"]

        if pending:

            report = pending.get("report") or {}

            findings = "\n".join(
                f"- {item}"
                for item in report.get("key_findings", [])[:6]
            )

            return (
                "Draft report awaiting approval.\n"
                f"{report.get('executive_summary', '')}\n"
                f"Key findings:\n{findings}"
            ).strip()

        return view.get("final_answer") or (
            f"Request ended with status {view['status']}."
        )

    # threads and history

    def create_thread(self, user_id: str, title: str = "") -> str:

        thread_id = self.conversations.create_thread(user_id, title)

        self._audit(
            "thread_created",
            "ok",
            user_id=user_id,
            thread_id=thread_id
        )

        return thread_id

    def list_threads(self, user_id: str) -> list[dict]:

        return self.conversations.list_threads(user_id)

    def history(self, user_id: str, thread_id: str) -> list[dict]:

        thread_id = self._require_owner(user_id, thread_id, "history")

        return self.conversations.recent_messages(
            user_id,
            thread_id,
            limit=50,
            char_budget=200000
        )

    # questions

    def ask(self, user_id: str, thread_id: str, question: str) -> dict:

        thread_id = self._require_owner(user_id, thread_id, "ask")

        question = (question or "").strip()

        if not question or len(question) > MAX_QUESTION_LENGTH:
            raise ValueError(
                f"Question must be 1-{MAX_QUESTION_LENGTH} characters"
            )

        with self._thread_lock(thread_id):

            status = self.thread_status(thread_id)

            if status == "awaiting_approval":
                raise ApprovalError(
                    "APPROVAL_PENDING",
                    "Approve or reject the pending report first"
                )

            if status == "needs_recovery":
                raise ApprovalError(
                    "RECOVERY_NEEDED",
                    "The previous run did not finish; recover it first"
                )

            # Context is built before this question is saved,
            # so it holds only earlier turns.
            context = build_context(
                self.conversations,
                self.memories,
                user_id,
                thread_id,
                question
            )

            self.conversations.add_message(
                user_id, thread_id, "user", question
            )

            self._audit(
                "question_submitted",
                "ok",
                user_id=user_id,
                thread_id=thread_id,
                question_sha256=_sha(question),
                question_length=len(question),
                history_count=context["history_count"],
                memory_count=len(context["memory_ids"])
            )

            # Fresh per-request state: nothing from the
            # previous run's plan, evidence or report survives.
            state = initial_state(
                question,
                thread_id=thread_id,
                run_id=uuid4().hex[:12],
                conversation_context=context["text"]
            )

            result = self._invoke("ask", user_id, thread_id, state)

            view = self._view(thread_id, result)

            self.conversations.add_message(
                user_id,
                thread_id,
                "assistant",
                self._assistant_message(view)
            )

            pending = view["pending_approval"]

            self._audit(
                "approval_requested" if pending else "run_finished",
                view["status"] or "unknown",
                user_id=user_id,
                thread_id=thread_id,
                request_id=pending["request_id"] if pending else None
            )

            return view

    # approval

    def pending_approval(self, reviewer_id: str, thread_id: str):
        """The pending draft, for its owner or an allowed
        reviewer. Viewing is not deciding: with independent
        approval the owner may see the draft but not decide."""

        thread_id = self._require_viewer(reviewer_id, thread_id)

        pending = self._approval_interrupts(self._snapshot(thread_id))

        return pending[0] if pending else None

    def can_decide(self, reviewer_id: str, thread_id: str) -> bool:
        """Whether this user may approve or reject the thread's
        report (the same rule submit_approval enforces)."""

        validate_user_id(reviewer_id)

        owner = self.conversations.get_owner(parse_thread_id(thread_id))

        return owner is not None and bool(
            self.approver_check(reviewer_id, owner)
        )

    def _require_viewer(self, user_id, thread_id) -> str:

        validate_user_id(user_id)

        thread_id = parse_thread_id(thread_id)

        owner = self.conversations.get_owner(thread_id)

        if owner is not None and (
            user_id == owner or self.approver_check(user_id, owner)
        ):
            return thread_id

        self._audit(
            "approval_denied",
            "unauthorised",
            user_id=user_id,
            thread_id=thread_id if owner else None
        )

        raise AccessDenied("Unknown thread")

    def _require_reviewer(self, reviewer_id, thread_id) -> str:

        validate_user_id(reviewer_id)

        thread_id = parse_thread_id(thread_id)

        owner = self.conversations.get_owner(thread_id)

        if owner is None or not self.approver_check(reviewer_id, owner):

            self._audit(
                "approval_denied",
                "unauthorised",
                user_id=reviewer_id,
                thread_id=thread_id if owner else None
            )

            raise AccessDenied("Unknown thread")

        return thread_id

    def submit_approval(
        self,
        reviewer_id: str,
        thread_id: str,
        request_id: str,
        digest: str,
        decision: str,
        reason: str = ""
    ) -> dict:
        """Apply a reviewer's decision to the exact request
        and digest they reviewed."""

        thread_id = self._require_reviewer(reviewer_id, thread_id)

        if decision not in DECISIONS:
            raise ValueError("decision must be approved or rejected")

        owner = self.conversations.get_owner(thread_id)

        with self._thread_lock(thread_id):

            pending = self._approval_interrupts(
                self._snapshot(thread_id)
            )

            if not pending:

                self._audit(
                    "approval_rejected",
                    "no_pending_approval",
                    user_id=reviewer_id,
                    thread_id=thread_id
                )

                raise ApprovalError(
                    "NO_PENDING_APPROVAL",
                    "There is no report awaiting approval"
                )

            current = pending[0]

            if (
                request_id != current["request_id"]
                or digest != current["digest"]
            ):

                self._audit(
                    "approval_rejected",
                    "stale_or_mismatched",
                    user_id=reviewer_id,
                    thread_id=thread_id,
                    submitted_request_id=str(request_id)[:64]
                )

                raise ApprovalError(
                    "STALE_APPROVAL",
                    "The decision does not match the report "
                    "awaiting approval; review it again"
                )

            # The saved state must still produce the digest
            # the reviewer saw (finalise checks again).
            state = self._snapshot(thread_id).values

            if compute_digest(state, request_id) != digest:

                self._audit(
                    "approval_rejected",
                    "report_changed",
                    user_id=reviewer_id,
                    thread_id=thread_id,
                    request_id=request_id
                )

                raise ApprovalError(
                    "REPORT_CHANGED",
                    "The report or its inputs changed after it "
                    "was prepared for review"
                )

            try:

                with self.engine.begin() as connection:

                    connection.execute(
                        text(
                            """
                            INSERT INTO memory.approval_decisions
                                (request_id, thread_id, digest,
                                 decision, reviewer_id, reason)
                            VALUES
                                (CAST(:request_id AS UUID),
                                 CAST(:thread_id AS UUID),
                                 :digest, :decision,
                                 :reviewer_id, :reason)
                            """
                        ),
                        {
                            "request_id": request_id,
                            "thread_id": thread_id,
                            "digest": digest,
                            "decision": decision,
                            "reviewer_id": reviewer_id,
                            "reason": (reason or "")[:1000]
                        }
                    )

            except IntegrityError:

                self._audit(
                    "approval_rejected",
                    "replayed_decision",
                    user_id=reviewer_id,
                    thread_id=thread_id,
                    request_id=request_id
                )

                raise ApprovalError(
                    "REPLAYED_DECISION",
                    "A decision was already recorded for this request"
                ) from None

            self._audit(
                "approval_decision",
                decision,
                user_id=reviewer_id,
                thread_id=thread_id,
                request_id=request_id
            )

            return self._resume(
                owner,
                thread_id,
                {
                    "request_id": request_id,
                    "digest": digest,
                    "decision": decision,
                    "reviewer_id": reviewer_id,
                    "reason": reason or ""
                }
            )

    def _resume(self, owner, thread_id, submission) -> dict:

        result = self._invoke(
            "resume", submission["reviewer_id"], thread_id,
            Command(resume=submission)
        )

        view = self._view(thread_id, result)

        request_id = submission["request_id"]

        if view["status"] == "completed" and view["files"]:

            with self.engine.begin() as connection:

                inserted = connection.execute(
                    text(
                        """
                        INSERT INTO memory.report_exports
                            (request_id, thread_id, digest,
                             markdown_path, pdf_path)
                        VALUES
                            (CAST(:request_id AS UUID),
                             CAST(:thread_id AS UUID), :digest,
                             :markdown_path, :pdf_path)
                        ON CONFLICT (request_id) DO NOTHING
                        """
                    ),
                    {
                        "request_id": request_id,
                        "thread_id": thread_id,
                        "digest": submission["digest"],
                        **view["files"]
                    }
                ).rowcount

            self._audit(
                "report_exported",
                "ok" if inserted else "already_exported",
                user_id=submission["reviewer_id"],
                thread_id=thread_id,
                request_id=request_id
            )

        else:

            self._audit(
                "approval_outcome",
                view["status"] or "unknown",
                user_id=submission["reviewer_id"],
                thread_id=thread_id,
                request_id=request_id
            )

        self.conversations.add_message(
            owner,
            thread_id,
            "assistant",
            view.get("final_answer")
            or f"Report {submission['decision']}."
        )

        return view

    def pending_for_reviewer(self, reviewer_id: str, limit: int = 50):
        """Reports awaiting a decision that this reviewer may
        decide, newest first."""

        validate_user_id(reviewer_id)

        with self.engine.connect() as connection:

            rows = connection.execute(
                text(
                    """
                    SELECT DISTINCT ON (a.thread_id)
                           a.thread_id, a.request_id, t.user_id,
                           t.title, a.event_time
                    FROM memory.audit_logs a
                    JOIN memory.conversation_threads t
                      ON t.thread_id = a.thread_id
                    LEFT JOIN memory.approval_decisions d
                      ON d.request_id = a.request_id
                    WHERE a.event_type = 'approval_requested'
                      AND d.request_id IS NULL
                    ORDER BY a.thread_id, a.event_time DESC
                    """
                )
            ).mappings().all()

        found = []

        for row in sorted(rows, key=lambda r: r["event_time"], reverse=True):

            if not self.approver_check(reviewer_id, row["user_id"]):
                continue

            thread_id = str(row["thread_id"])
            pending = self._approval_interrupts(self._snapshot(thread_id))

            if pending and pending[0]["request_id"] == str(row["request_id"]):

                found.append({
                    "thread_id": thread_id,
                    "owner_id": row["user_id"],
                    "title": row["title"],
                    "request_id": pending[0]["request_id"],
                    "question": pending[0].get("question"),
                    "requested_at": row["event_time"].isoformat()
                })

            if len(found) >= limit:
                break

        return found

    def exports(self, reviewer_id: str, thread_id: str) -> list[dict]:
        """Approved exports of a thread, for its owner or an
        allowed reviewer."""

        thread_id = self._require_viewer(reviewer_id, thread_id)

        with self.engine.connect() as connection:

            rows = connection.execute(
                text(
                    """
                    SELECT e.request_id, e.digest, e.markdown_path,
                           e.pdf_path, e.exported_at,
                           d.reviewer_id
                    FROM memory.report_exports e
                    JOIN memory.approval_decisions d
                      ON d.request_id = e.request_id
                    WHERE e.thread_id = CAST(:t AS UUID)
                    ORDER BY e.exported_at DESC
                    """
                ),
                {"t": thread_id}
            ).mappings().all()

        return [
            {
                "request_id": str(row["request_id"]),
                "digest": row["digest"],
                "markdown_path": row["markdown_path"],
                "pdf_path": row["pdf_path"],
                "exported_at": row["exported_at"].isoformat(),
                "approved_by": row["reviewer_id"]
            }
            for row in rows
        ]

    # recovery

    def recover(self, user_id: str, thread_id: str) -> dict:
        """Finish a run that stopped because of an error or a
        crash. Distinct from approval: a pending approval is
        only resumed here if its decision was already
        recorded (crash between decision and resume)."""

        thread_id = self._require_owner(user_id, thread_id, "recover")

        with self._thread_lock(thread_id):

            snapshot = self._snapshot(thread_id)

            pending = self._approval_interrupts(snapshot)

            if pending:

                current = pending[0]

                with self.engine.connect() as connection:

                    recorded = connection.execute(
                        text(
                            """
                            SELECT decision, reviewer_id,
                                   digest, reason
                            FROM memory.approval_decisions
                            WHERE request_id =
                                  CAST(:request_id AS UUID)
                            """
                        ),
                        {"request_id": current["request_id"]}
                    ).mappings().first()

                if recorded is None:
                    raise ApprovalError(
                        "APPROVAL_PENDING",
                        "Waiting for a reviewer decision"
                    )

                self._audit(
                    "recovery",
                    "resume_recorded_decision",
                    user_id=user_id,
                    thread_id=thread_id,
                    request_id=current["request_id"]
                )

                return self._resume(
                    user_id,
                    thread_id,
                    {
                        "request_id": current["request_id"],
                        "digest": recorded["digest"],
                        "decision": recorded["decision"],
                        "reviewer_id": recorded["reviewer_id"],
                        "reason": recorded["reason"]
                    }
                )

            if not snapshot.next:
                raise ApprovalError(
                    "NOTHING_TO_RECOVER",
                    "The thread has no unfinished run"
                )

            self._audit(
                "recovery",
                "resume_failed_run",
                user_id=user_id,
                thread_id=thread_id
            )

            result = self._invoke("recover", user_id, thread_id, None)

            view = self._view(thread_id, result)

            self.conversations.add_message(
                user_id,
                thread_id,
                "assistant",
                self._assistant_message(view)
            )

            return view

    # long-term memory

    def save_memory(self, user_id: str, kind: str, content: str) -> str:

        memory_id = self.memories.save(user_id, kind, content)

        self._audit("memory_saved", "ok", user_id=user_id, kind=kind)

        return memory_id

    def list_memories(self, user_id: str) -> list[dict]:

        return self.memories.list_memories(user_id)

    def delete_memory(self, user_id: str, memory_id: str) -> bool:

        deleted = self.memories.delete(user_id, memory_id)

        self._audit(
            "memory_deleted",
            "ok" if deleted else "not_found",
            user_id=user_id
        )

        return deleted
