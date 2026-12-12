from typing import TypedDict, Literal


class AgentTask(TypedDict):

    task_id: str

    agent: Literal[
        "sql",
        "research",
        "analytics"
    ]

    instruction: str

    analysis_type: str

    status: Literal[
        "pending",
        "running",
        "completed",
        "failed"
    ]

    attempts: int


class EnterpriseState(TypedDict, total=False):

    question: str

    plan: list[AgentTask]

    current_task: AgentTask | None

    evidence: dict

    report: dict

    validation: dict

    validation_feedback: list[str]

    errors: list[dict]

    execution_log: list[dict]

    report_attempts: int

    charts: list[str]

    files: dict

    status: str

    final_answer: str

    # Phase 6: one record per MCP (or direct) tool call:
    # tool, status, correlation_id, duration_ms,
    # attempts, via, task_id. No session objects.
    tool_calls: list[dict]

    # Phase 7: per-request identity and approval.
    thread_id: str

    run_id: str

    conversation_context: str

    approval: dict

    approval_decision: dict