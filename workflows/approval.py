"""Human approval before any report export.

Flow: validation passed -> prepare_approval (request id and
digest, saved in the checkpoint) -> human_approval (LangGraph
interrupt) -> finalise (export) or approval_stop (no export).

The digest is SHA-256 over canonical JSON of everything the
export depends on: thread, request id, question, report,
validation result, evidence and the bytes of each chart. A
reviewer must send back the request id and digest they
actually reviewed. finalise recomputes the digest from the
current state, so a report changed after review is not
exported.

No side effects happen before the interrupt: the human
approval node is re-executed on resume, so it only reads state
and calls interrupt().
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from langgraph.types import interrupt


DECISIONS = ("approved", "rejected")


def canonical_json(value) -> str:

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str
    )


def _file_sha256(path: str) -> str | None:

    file = Path(path)

    if not file.is_file():
        return None

    return hashlib.sha256(file.read_bytes()).hexdigest()


def digest_inputs(state: dict, request_id: str) -> dict:

    return {

        "thread_id": state.get("thread_id"),

        "request_id": request_id,

        "question": state.get("question"),

        "report": state.get("report"),

        "validation_approved": bool(
            (state.get("validation") or {}).get("approved")
        ),

        "evidence": state.get("evidence"),

        "charts": [

            {"path": chart, "sha256": _file_sha256(chart)}

            for chart in state.get("charts", [])

        ]

    }


def compute_digest(state: dict, request_id: str) -> str:

    return hashlib.sha256(
        canonical_json(
            digest_inputs(state, request_id)
        ).encode("utf-8")
    ).hexdigest()


def approval_payload(state: dict) -> dict:
    """What the reviewer sees. They must echo request_id and
    digest back with their decision."""

    approval = state["approval"]

    report = state.get("report") or {}

    return {

        "type": "report_approval",

        "thread_id": state.get("thread_id"),

        "request_id": approval["request_id"],

        "digest": approval["digest"],

        "question": state.get("question"),

        "report": report,

        "evidence_ids": sorted(state.get("evidence", {})),

        "charts": list(state.get("charts", []))

    }


def verify_submission(approval: dict, submission) -> list[str]:
    """Compare a reviewer submission with the pending
    request. Never substitutes current values for the
    submitted ones."""

    if not isinstance(submission, dict):
        return ["Decision must be an object"]

    problems = []

    if submission.get("request_id") != approval.get("request_id"):
        problems.append("request_id does not match the pending request")

    if submission.get("digest") != approval.get("digest"):
        problems.append("digest does not match the reviewed report")

    if submission.get("decision") not in DECISIONS:
        problems.append("decision must be approved or rejected")

    if not submission.get("reviewer_id"):
        problems.append("reviewer identity is missing")

    return problems


def prepare_approval_node(state: dict):

    request_id = str(uuid4())

    return {

        "approval": {
            "request_id": request_id,
            "digest": compute_digest(state, request_id),
            "prepared_at": datetime.now(timezone.utc).isoformat()
        },

        "approval_decision": {},

        "status": "awaiting_approval"

    }


def human_approval_node(state: dict):

    submission = interrupt(approval_payload(state))

    problems = verify_submission(state["approval"], submission)

    if problems:

        return {
            "status": "approval_invalid",
            "approval_decision": {
                "decision": "invalid",
                "problems": problems
            }
        }

    return {

        "status": submission["decision"],

        "approval_decision": {
            "decision": submission["decision"],
            "request_id": submission["request_id"],
            "digest": submission["digest"],
            "reviewer_id": submission["reviewer_id"],
            "reason": str(submission.get("reason", ""))[:1000],
            "decided_at": datetime.now(timezone.utc).isoformat()
        }

    }


def route_approval(state: dict) -> str:

    if state.get("status") == "approved":
        return "finalise"

    return "approval_stop"


def approval_stop_node(state: dict):

    decision = (state.get("approval_decision") or {}).get("decision")

    if decision == "rejected":
        message = "The reviewer rejected the report. Nothing was exported."
        status = "rejected"
    else:
        message = "The approval decision was invalid. Nothing was exported."
        status = "approval_invalid"

    return {
        "status": status,
        "files": {},
        "final_answer": message
    }


def export_check(state: dict) -> list[str]:
    """Re-verified immediately before export."""

    approval = state.get("approval") or {}

    decision = state.get("approval_decision") or {}

    problems = []

    if not (state.get("validation") or {}).get("approved"):
        problems.append("report has not passed validation")

    if decision.get("decision") != "approved":
        problems.append("report has not been approved")

    if not decision.get("reviewer_id"):
        problems.append("approval has no reviewer identity")

    if (
        decision.get("request_id") != approval.get("request_id")
        or decision.get("digest") != approval.get("digest")
    ):
        problems.append("approval does not match the pending request")

    elif compute_digest(
        state,
        approval.get("request_id")
    ) != approval.get("digest"):
        problems.append("report or export inputs changed after review")

    return problems
