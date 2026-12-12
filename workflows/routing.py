from workflows.state import EnterpriseState

from workflows.nodes import MAX_REPORT_ATTEMPTS


def route_supervisor(state: EnterpriseState):

    status = state["status"]

    if status == "planned":

        return "dispatcher"

    if status == "unsupported":

        return "end"

    return "failure"


def route_dispatcher(state: EnterpriseState):

    status = state["status"]

    if status == "failed":

        return "failure"

    if status == "tasks_completed":

        return "reporting"

    task = state.get("current_task")

    if task is None:

        return "failure"

    return task["agent"]


def route_reporting(state: EnterpriseState):

    if state["status"] == "report_generated":

        return "validation"

    if state["report_attempts"] < MAX_REPORT_ATTEMPTS:

        return "reporting"

    return "failure"


def route_validation(state: EnterpriseState):

    if state["status"] == "validated":

        # Phase 7: a human approves before any export.
        return "prepare_approval"

    if state["report_attempts"] < MAX_REPORT_ATTEMPTS:

        return "reporting"

    return "failure"