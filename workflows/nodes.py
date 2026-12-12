from datetime import datetime, timezone

from agents.supervisor import SupervisorAgent
from agents.sql_agent import SQLAgent
from agents.analytics_agent import AnalyticsAgent
from agents.reporting_agent import ReportingAgent
from agents.validation_agent import ValidationAgent

from rag.retriever import retrieve_documents

from tools.chart_generator import generate_chart
from tools.report_generator import generate_report_files

from workflows.state import EnterpriseState


MAX_TASK_ATTEMPTS = 3

MAX_REPORT_ATTEMPTS = 3


def log_event(state, agent, status, message):

    event = {

        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),

        "agent": agent,

        "status": status,

        "message": message

    }

    print(f"[{agent}] {status}: {message}")

    return state.get("execution_log", []) + [event]




def supervisor_node(state: EnterpriseState):

    try:

        result = SupervisorAgent().run(
            state["question"]
        )

        if not result["supported"]:

            return {

                "status": "unsupported",

                "final_answer": result["reason"],

                "execution_log": log_event(
                    state,
                    "supervisor",
                    "unsupported",
                    result["reason"]
                )

            }

        return {

            "plan": result["plan"],

            "status": "planned",

            "execution_log": log_event(
                state,
                "supervisor",
                "completed",
                f"Created {len(result['plan'])} tasks"
            )

        }

    except Exception as error:

        return {

            "status": "failed",

            "errors": state.get("errors", []) + [

                {
                    "agent": "supervisor",
                    "error": str(error)
                }

            ],

            "execution_log": log_event(
                state,
                "supervisor",
                "failed",
                str(error)
            )

        }


def dispatcher_node(state: EnterpriseState):

    plan = [

        dict(task)

        for task in state["plan"]

    ]

    if any(
        task["status"] == "failed"
        for task in plan
    ):

        return {

            "status": "failed",

            "current_task": None

        }

    for task in plan:

        if task["status"] == "pending":

            task["status"] = "running"

            task["attempts"] += 1

            return {

                "plan": plan,

                "current_task": task,

                "status": "executing",

                "execution_log": log_event(
                    state,
                    "dispatcher",
                    "running",
                    task["task_id"]
                    + ": "
                    + task["instruction"]
                )

            }

    if all(
        task["status"] == "completed"
        for task in plan
    ) and plan:

        return {

            "current_task": None,

            "status": "tasks_completed"

        }

    return {

        "status": "failed",

        "current_task": None

    }


def complete_task(
    state,
    evidence_updates,
    charts=None
):

    current = state["current_task"]

    plan = [

        {
            **task,

            "status": "completed"

        }

        if task["task_id"] == current["task_id"]

        else dict(task)

        for task in state["plan"]

    ]

    evidence = {

        **state.get("evidence", {}),

        **evidence_updates

    }

    return {

        "plan": plan,

        "current_task": None,

        "evidence": evidence,

        "charts": (
            state.get("charts", [])
            + (charts or [])
        ),

        "execution_log": log_event(
            state,
            current["agent"],
            "completed",
            current["task_id"]
        )

    }


def fail_task(state, error):

    current = state["current_task"]

    can_retry = (
        current["attempts"] < MAX_TASK_ATTEMPTS
    )

    next_status = (

        "pending"

        if can_retry

        else "failed"

    )

    plan = [

        {
            **task,

            "status": next_status

        }

        if task["task_id"] == current["task_id"]

        else dict(task)

        for task in state["plan"]

    ]

    return {

        "plan": plan,

        "current_task": None,

        "errors": state.get("errors", []) + [

            {

                "task_id": current["task_id"],

                "agent": current["agent"],

                "attempt": current["attempts"],

                "error": str(error)

            }

        ],

        "execution_log": log_event(

            state,

            current["agent"],

            "retrying" if can_retry else "failed",

            str(error)

        )

    }

def sql_node(state: EnterpriseState):

    task = state["current_task"]

    try:

        result = SQLAgent().run(
            task["instruction"]
        )

        task_number = task["task_id"][1:]

        return complete_task(

            state,

            {
                f"Q{task_number}": result
            }

        )

    except Exception as error:

        return fail_task(state, error)

def research_node(state: EnterpriseState):

    task = state["current_task"]

    try:

        documents = retrieve_documents(
            task["instruction"]
        )

        if not documents:

            raise ValueError(
                "No relevant documents retrieved"
            )

        evidence = {}

        existing_sources = [

            int(key[1:])

            for key in state.get("evidence", {})

            if key.startswith("S")
            and key[1:].isdigit()

        ]

        start = max(
            existing_sources,
            default=0
        ) + 1

        for index, document in enumerate(
            documents,
            start=start
        ):

            evidence[f"S{index}"] = {

                "source": document["document_name"],

                "content": document["content"],

                "chunk_index": document.get(
                    "chunk_index"
                ),

                "task_id": task["task_id"]

            }

        return complete_task(
            state,
            evidence
        )

    except Exception as error:

        return fail_task(state, error)

def analytics_node(state: EnterpriseState):

    task = state["current_task"]

    try:

        analysis_type = task["analysis_type"]

        result = AnalyticsAgent().run(
            analysis_type
        )

        charts = []

        if analysis_type in [

            "churn",

            "revenue",

            "support"

        ]:

            chart_path = generate_chart(result)

            charts.append(chart_path)

        task_number = task["task_id"][1:]

        return complete_task(

            state,

            {
                f"A{task_number}": result
            },

            charts=charts

        )

    except Exception as error:

        return fail_task(state, error)

def reporting_node(state: EnterpriseState):

    attempts = state.get(
        "report_attempts", 0
    ) + 1

    try:

        question = state["question"]

        feedback = state.get(
            "validation_feedback", []
        )

        if feedback:

            question += (

                "\n\nCorrect the previous report."

                "\nValidation feedback:\n"

                + "\n".join(feedback)

            )

        report = ReportingAgent().run(

            question,

            state["evidence"]

        )

        return {

            "report": report,

            "report_attempts": attempts,

            "status": "report_generated",

            "execution_log": log_event(
                state,
                "reporting",
                "completed",
                f"Report attempt {attempts}"
            )

        }

    except Exception as error:

        return {

            "report_attempts": attempts,

            "status": "report_error",

            "errors": state.get("errors", []) + [

                {

                    "agent": "reporting",

                    "error": str(error)

                }

            ],

            "execution_log": log_event(
                state,
                "reporting",
                "failed",
                str(error)
            )

        }

def validation_node(state: EnterpriseState):

    try:

        validation = ValidationAgent().run(

            state["report"],

            state["evidence"]

        )

        feedback = (

            validation.get(
                "deterministic_issues", []
            )

            +

            validation.get(
                "unsupported_claims", []
            )

            +

            validation.get(
                "llm_issues", []
            )

        )

        approved = validation["approved"]

        return {

            "validation": validation,

            "validation_feedback": feedback,

            "status": (

                "validated"

                if approved

                else "validation_failed"

            ),

            "execution_log": log_event(

                state,

                "validation",

                "passed" if approved else "rejected",

                "Report approved by automated checks"

                if approved

                else "; ".join(feedback)

            )

        }

    except Exception as error:

        return {

            "status": "validation_failed",

            "validation": {
                "approved": False
            },

            "validation_feedback": [

                f"Validation error: {error}"

            ],

            "errors": state.get("errors", []) + [

                {

                    "agent": "validation",

                    "error": str(error)

                }

            ]

        }

def finalise_node(state: EnterpriseState):

    try:

        if not state["validation"]["approved"]:

            raise ValueError(
                "Report has not passed validation"
            )

        files = generate_report_files(

            report=state["report"],

            validation=state["validation"],

            evidence=state["evidence"],

            charts=state.get("charts", [])

        )

        return {

            "files": files,

            "status": "completed",

            "final_answer": state["report"][
                "executive_summary"
            ],

            "execution_log": log_event(
                state,
                "finalise",
                "completed",
                "Report exported for human review"
            )

        }

    except Exception as error:

        return {

            "status": "failed",

            "final_answer": "Report export failed.",

            "errors": state.get("errors", []) + [

                {

                    "agent": "finalise",

                    "error": str(error)

                }

            ]

        }


def failure_node(state: EnterpriseState):

    return {

        "status": "failed",

        "final_answer": (

            "The workflow could not complete safely. "

            "Review the execution logs and errors."

        ),

        "files": {},

        "execution_log": log_event(
            state,
            "workflow",
            "failed",
            "Workflow terminated safely"
        )

    }   