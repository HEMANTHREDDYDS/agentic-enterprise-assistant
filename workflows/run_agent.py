"""Entry points for the enterprise assistant.

python -m workflows.run_agent
    Persistent multi-turn CLI (PostgreSQL checkpoints, memory
    and human approval). Uses a DEVELOPMENT-ONLY identity from
    DEV_USER_ID or the OS user name; Phase 9 adds real auth.

run_agent() / resume_agent()
    In-memory development path (no persistence) used by tests
    and quick experiments. Also stops for approval.
"""

import getpass
import json
import sys
from pathlib import Path
from uuid import uuid4

from langgraph.types import Command

from mcp_server.client import shutdown_mcp_client


RECURSION_LIMIT = 60


def initial_state(
    question: str,
    thread_id: str | None = None,
    run_id: str | None = None,
    conversation_context: str = ""
):
    """A complete per-request state. Every field is reset so
    nothing from a previous run on the same thread (plan,
    evidence, report, approval) carries over."""

    return {

        "question": question,

        "plan": [],

        "current_task": None,

        "evidence": {},

        "report": {},

        "validation": {},

        "validation_feedback": [],

        "errors": [],

        "execution_log": [],

        "report_attempts": 0,

        "charts": [],

        "files": {},

        "status": "started",

        "final_answer": "",

        "tool_calls": [],

        "thread_id": thread_id or str(uuid4()),

        "run_id": run_id or uuid4().hex[:12],

        "conversation_context": conversation_context,

        "approval": {},

        "approval_decision": {}

    }


def _config(thread_id: str) -> dict:

    return {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": RECURSION_LIMIT
    }


def _pending(result: dict) -> dict | None:

    for item in result.get("__interrupt__", ()) or ():

        value = getattr(item, "value", None)

        if isinstance(value, dict) and value.get("type") == "report_approval":
            return value

    return None


def _write_log(result: dict):

    log_directory = Path("logs")

    log_directory.mkdir(exist_ok=True)

    (log_directory / f"execution_{result['thread_id']}.json").write_text(
        json.dumps(
            result.get("execution_log", []),
            indent=2,
            default=str
        ),
        encoding="utf-8"
    )


def run_agent(question: str, thread_id: str | None = None):
    """In-memory run. Returns status awaiting_approval with
    pending_approval when a validated report needs review."""

    from workflows.graph import enterprise_graph

    state = initial_state(question, thread_id=thread_id)

    thread_id = state["thread_id"]

    result = enterprise_graph.invoke(state, config=_config(thread_id))

    result["thread_id"] = thread_id

    result["pending_approval"] = _pending(result)

    _write_log(result)

    return result


def resume_agent(thread_id: str, submission: dict):
    """Resume an in-memory run with a reviewer decision.

    The submission must carry the request_id and digest that
    were reviewed. A mismatch is refused here and the run stays
    pending; it is never replaced with the current values."""

    from workflows.graph import enterprise_graph

    config = _config(thread_id)

    snapshot = enterprise_graph.get_state(config)

    pending = [
        item.value
        for item in snapshot.interrupts
        if isinstance(item.value, dict)
        and item.value.get("type") == "report_approval"
    ]

    if not pending:
        raise ValueError("No report is awaiting approval")

    if (
        submission.get("request_id") != pending[0]["request_id"]
        or submission.get("digest") != pending[0]["digest"]
    ):
        raise ValueError(
            "Decision does not match the pending report"
        )

    result = enterprise_graph.invoke(
        Command(resume=submission),
        config=config
    )

    result["thread_id"] = thread_id

    result["pending_approval"] = _pending(result)

    _write_log(result)

    return result


# Persistent CLI

HELP = """Commands:
  /remember <text>   save project context to long-term memory
  /prefer <text>     save a presentation preference
  /memories          list your saved memories
  /forget <id>       delete one of your memories
  /history           show this thread's messages
  /recover           finish a run that stopped with an error
  /exit              quit"""


def _print_view(view: dict):

    print(f"\nSTATUS: {view['status']}")

    if view.get("final_answer"):
        print(f"\n{view['final_answer']}")

    for call in view.get("tool_calls", []):
        print(
            f"  tool: {call.get('task_id')} {call['tool']} "
            f"via {call.get('via')} [{call['status']}]"
        )

    for error in view.get("errors", [])[-3:]:
        print(f"  error: {error.get('error')}")

    if view.get("files"):
        print(f"\nFILES: {view['files']}")


def _review(runner, user_id: str, thread_id: str, pending: dict):

    report = pending.get("report") or {}

    print("\n" + "=" * 60)
    print("DRAFT REPORT - HUMAN APPROVAL REQUIRED")
    print("=" * 60)
    print(report.get("title", ""))
    print(f"\n{report.get('executive_summary', '')}")

    for item in report.get("key_findings", []):
        print(f"  - {item}")

    print("\nRecommendations:")

    for item in report.get("recommendations", []):
        print(f"  - {item}")

    print(f"\nEvidence: {', '.join(pending.get('evidence_ids', []))}")
    print(f"Request:  {pending['request_id']}")
    print(f"Digest:   {pending['digest']}")

    choice = input(
        "\n[a]pprove, [r]eject, or [l]ater? "
    ).strip().lower()

    if choice not in ("a", "r"):
        print("Left pending. It stays saved; approve it later.")
        return

    reason = input("Reason (optional): ").strip()

    view = runner.submit_approval(
        reviewer_id=user_id,
        thread_id=thread_id,
        # Send back exactly what was shown.
        request_id=pending["request_id"],
        digest=pending["digest"],
        decision="approved" if choice == "a" else "rejected",
        reason=reason
    )

    _print_view(view)


def _handle_command(runner, user_id, thread_id, line) -> bool:

    command, _, argument = line.partition(" ")

    if command == "/exit":
        return False

    if command == "/remember":
        print("saved:", runner.save_memory(user_id, "project_context", argument))

    elif command == "/prefer":
        print("saved:", runner.save_memory(user_id, "preference", argument))

    elif command == "/memories":
        for item in runner.list_memories(user_id):
            print(f"  {item['memory_id']} [{item['kind']}] {item['content']}")

    elif command == "/forget":
        print("deleted" if runner.delete_memory(user_id, argument) else "not found")

    elif command == "/history":
        for message in runner.history(user_id, thread_id):
            print(f"  {message['role']}: {message['content'][:300]}")

    elif command == "/recover":
        _print_view(runner.recover(user_id, thread_id))

    else:
        print(HELP)

    return True


def main():

    from config.settings import settings
    from memory.security import AccessDenied, ApprovalError
    from workflows.persistent_runner import EnterpriseRunner

    user_id = settings.DEV_USER_ID or getpass.getuser()

    print("=" * 60)
    print("AGENTIC AI ENTERPRISE ASSISTANT")
    print("=" * 60)
    print(f"User: {user_id} (development identity, not authentication)")

    with EnterpriseRunner() as runner:

        thread_id = sys.argv[1] if len(sys.argv) > 1 else None

        if thread_id:
            runner.history(user_id, thread_id)  # ownership check
        else:
            thread_id = runner.create_thread(user_id, "CLI session")

        print(f"Thread: {thread_id}")
        print("Resume later with: python -m workflows.run_agent " + thread_id)
        print(HELP)

        pending = runner.pending_approval(user_id, thread_id)

        if pending:
            _review(runner, user_id, thread_id, pending)

        while True:

            try:
                line = input("\nYou: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not line:
                continue

            try:

                if line.startswith("/"):

                    if not _handle_command(runner, user_id, thread_id, line):
                        break

                    continue

                view = runner.ask(user_id, thread_id, line)

                _print_view(view)

                if view["pending_approval"]:
                    _review(runner, user_id, thread_id, view["pending_approval"])

            except (AccessDenied, ApprovalError, ValueError) as error:
                print(f"Refused: {error}")


if __name__ == "__main__":

    try:
        main()
    finally:
        shutdown_mcp_client()
