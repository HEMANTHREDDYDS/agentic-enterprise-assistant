from typing import TypedDict

from langgraph.graph import StateGraph, START, END


class DemoState(TypedDict):

    question: str
    answer: str


def process_question(state: DemoState):

    return {
        "answer": f"Processing: {state['question']}"
    }


builder = StateGraph(DemoState)

builder.add_node("process", process_question)

builder.add_edge(START, "process")

builder.add_edge("process", END)

graph = builder.compile()


result = graph.invoke({

    "question": "Analyse customer churn",

    "answer": ""

})

print(result)