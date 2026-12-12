import json

from uuid import uuid4

from pathlib import Path

from mcp_server.client import shutdown_mcp_client

from workflows.graph import enterprise_graph


def initial_state(question: str):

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

        "tool_calls": []

    }


def run_agent(question: str):

    thread_id = str(uuid4())

    config = {

        "configurable": {

            "thread_id": thread_id

        },

        "recursion_limit": 60

    }

    result = enterprise_graph.invoke(

        initial_state(question),

        config=config

    )

    result["thread_id"] = thread_id

    log_directory = Path("logs")

    log_directory.mkdir(exist_ok=True)

    log_path = (

        log_directory

        / f"execution_{thread_id}.json"

    )

    log_path.write_text(

        json.dumps(

            result.get("execution_log", []),

            indent=2,

            default=str

        ),

        encoding="utf-8"

    )

    return result


if __name__ == "__main__":

    print("=" * 60)

    print("AGENTIC AI ENTERPRISE ASSISTANT")

    print("=" * 60)

    question = input(
        "\nEnter your business question: "
    )

    try:

        result = run_agent(question)

    finally:

        # Stop the MCP server subprocess cleanly.
        shutdown_mcp_client()

    print("\nFINAL STATUS:")

    print(result["status"])

    print("\nFINAL ANSWER:")

    print(result.get("final_answer"))

    print("\nEXECUTION PLAN:")

    print(
        json.dumps(
            result.get("plan", []),
            indent=2
        )
    )

    print("\nTOOL CALLS:")

    for call in result.get("tool_calls", []):

        print(
            f"- {call.get('task_id')} "
            f"{call['tool']} via {call.get('via')} "
            f"[{call['status']}] "
            f"correlation_id={call.get('correlation_id')}"
        )

    print("\nGENERATED FILES:")

    print(result.get("files"))

    if result.get("errors"):

        print("\nRECORDED ERRORS:")

        print(
            json.dumps(
                result["errors"],
                indent=2
            )
        )