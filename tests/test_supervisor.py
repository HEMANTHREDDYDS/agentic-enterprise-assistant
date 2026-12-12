from workflows.routing import (

    route_supervisor,

    route_dispatcher,

    route_validation

)


def test_supervisor_supported():

    state = {
        "status": "planned"
    }

    assert route_supervisor(state) == "dispatcher"


def test_supervisor_unsupported():

    state = {
        "status": "unsupported"
    }

    assert route_supervisor(state) == "end"


def test_sql_routing():

    state = {

        "status": "executing",

        "current_task": {

            "agent": "sql"

        }

    }

    assert route_dispatcher(state) == "sql"


def test_research_routing():

    state = {

        "status": "executing",

        "current_task": {

            "agent": "research"

        }

    }

    assert route_dispatcher(state) == "research"


def test_analytics_routing():

    state = {

        "status": "executing",

        "current_task": {

            "agent": "analytics"

        }

    }

    assert route_dispatcher(state) == "analytics"


def test_reporting_routing():

    state = {

        "status": "tasks_completed"

    }

    assert route_dispatcher(state) == "reporting"


def test_validation_retry():

    state = {

        "status": "validation_failed",

        "report_attempts": 1

    }

    assert route_validation(state) == "reporting"


def test_validation_max_retries():

    state = {

        "status": "validation_failed",

        "report_attempts": 3

    }

    assert route_validation(state) == "failure"


def test_validation_success():

    state = {

        "status": "validated",

        "report_attempts": 1

    }

    # Phase 7: validated reports go to human approval
    # before any export.
    assert route_validation(state) == "prepare_approval"

def test_stray_analysis_type_on_sql_task_is_dropped():

    # Phase 8: the planner sometimes labels a SQL task
    # about churn predictions with analysis_type "churn".
    # The SQL agent ignores the field, so the plan keeps
    # the task with analysis_type "none" instead of failing.
    from langchain_core.runnables import RunnableLambda

    from agents.supervisor import (
        PlannedTask,
        SupervisorAgent,
        TaskPlan,
    )

    plan = TaskPlan(
        supported=True,
        reason="ok",
        tasks=[
            PlannedTask(
                agent="sql",
                instruction="Count high-risk customers",
                analysis_type="churn",
            ),
            PlannedTask(
                agent="analytics",
                instruction="Churn KPIs",
                analysis_type="churn",
            ),
        ],
    )

    agent = SupervisorAgent.__new__(SupervisorAgent)
    agent.llm = RunnableLambda(lambda _: plan)

    result = agent.run("question")

    assert [
        (t["agent"], t["analysis_type"]) for t in result["plan"]
    ] == [("sql", "none"), ("analytics", "churn")]


def test_analysis_type_label_is_removed_from_instructions():

    # Phase 12: the planner copied "Use the analysis_type none."
    # into a SQL instruction; the SQL agent then filtered on a
    # non-existent analysis_type column (SQLSTATE 42703).
    from langchain_core.runnables import RunnableLambda

    from agents.supervisor import (
        PlannedTask,
        SupervisorAgent,
        TaskPlan,
        clean_instruction,
    )

    assert clean_instruction(
        "Retrieve high-risk customers using the churn risk "
        "predictions. Use the analysis_type none."
    ) == "Retrieve high-risk customers using the churn risk predictions."
    assert clean_instruction(
        "Analyze churn by contract. Use the churn analysis type."
    ) == "Analyze churn by contract."
    assert clean_instruction("Count customers by contract") == \
        "Count customers by contract"
    # never leaves an empty instruction
    assert clean_instruction("Use analysis type churn") == \
        "Use analysis type churn"

    plan = TaskPlan(
        supported=True,
        reason="ok",
        tasks=[
            PlannedTask(
                agent="sql",
                instruction="Count high-risk customers. "
                            "Use the analysis_type none.",
            ),
        ],
    )

    agent = SupervisorAgent.__new__(SupervisorAgent)
    agent.llm = RunnableLambda(lambda _: plan)

    result = agent.run("question")

    assert result["plan"][0]["instruction"] == "Count high-risk customers."
