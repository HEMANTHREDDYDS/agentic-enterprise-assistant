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