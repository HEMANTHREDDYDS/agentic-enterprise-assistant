from langgraph.graph import StateGraph, START, END

from langgraph.checkpoint.memory import InMemorySaver

from workflows.state import EnterpriseState

from workflows.nodes import (

    supervisor_node,

    dispatcher_node,

    sql_node,

    research_node,

    analytics_node,

    reporting_node,

    validation_node,

    finalise_node,

    failure_node

)

from workflows.routing import (

    route_supervisor,

    route_dispatcher,

    route_reporting,

    route_validation

)


def build_graph(checkpointer=None):

    builder = StateGraph(EnterpriseState)

    # Register all workflow nodes.

    builder.add_node(
        "supervisor", supervisor_node
    )

    builder.add_node(
        "dispatcher", dispatcher_node
    )

    builder.add_node(
        "sql", sql_node
    )

    builder.add_node(
        "research", research_node
    )

    builder.add_node(
        "analytics", analytics_node
    )

    builder.add_node(
        "reporting", reporting_node
    )

    builder.add_node(
        "validation", validation_node
    )

    builder.add_node(
        "finalise", finalise_node
    )

    builder.add_node(
        "failure", failure_node
    )

    # Entry point.

    builder.add_edge(
        START, "supervisor"
    )

    # Supervisor routing.

    builder.add_conditional_edges(

        "supervisor",

        route_supervisor,

        {

            "dispatcher": "dispatcher",

            "failure": "failure",

            "end": END

        }

    )

    # Dynamic agent selection.

    builder.add_conditional_edges(

        "dispatcher",

        route_dispatcher,

        {

            "sql": "sql",

            "research": "research",

            "analytics": "analytics",

            "reporting": "reporting",

            "failure": "failure"

        }

    )

    # Return control after each specialist task.

    builder.add_edge(
        "sql", "dispatcher"
    )

    builder.add_edge(
        "research", "dispatcher"
    )

    builder.add_edge(
        "analytics", "dispatcher"
    )

    # Reporting retries.

    builder.add_conditional_edges(

        "reporting",

        route_reporting,

        {

            "validation": "validation",

            "reporting": "reporting",

            "failure": "failure"

        }

    )

    # Validation feedback loop.

    builder.add_conditional_edges(

        "validation",

        route_validation,

        {

            "finalise": "finalise",

            "reporting": "reporting",

            "failure": "failure"

        }

    )

    builder.add_edge(
        "finalise", END
    )

    builder.add_edge(
        "failure", END
    )

    return builder.compile(
        checkpointer=checkpointer
    )


memory = InMemorySaver()

enterprise_graph = build_graph(
    checkpointer=memory
)