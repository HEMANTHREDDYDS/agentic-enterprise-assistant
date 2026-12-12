from pydantic import BaseModel, Field

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.tools import tool

from config.llm import get_llm

from database.schema_context import SCHEMA_CONTEXT

from tools.sql_executor import execute_sql


class SQLResponse(BaseModel):

    sql: str = Field(
        description="A single PostgreSQL SELECT query"
    )


SQL_PROMPT = ChatPromptTemplate.from_messages([

    (
        "system",
        """
You are an enterprise PostgreSQL analytics agent.

Generate one read-only SELECT query.

Rules:

- Use only the provided database schema.
- Fully qualify all physical table names.
- Prefer approved analytics views.
- Never generate INSERT, UPDATE, DELETE or DDL.
- Never access system tables.
- Never invent columns or data.
- Use NULLIF to prevent division by zero.
- Avoid SELECT * unless necessary.
- Use aggregate queries for population-level KPIs.
- Limit detailed customer records to 100 rows.
- Use only common analytical SQL functions.
- Return the requested structured SQL output.

Database schema:

{schema}
        """
    ),

    (
        "human",
        "{question}"
    )

])


class SQLAgent:

    def __init__(self, executor=None):

        self.llm = get_llm().with_structured_output(
            SQLResponse
        )

        # Phase 6: the graph passes an MCP-backed
        # executor; the default keeps direct execution.
        self.execute = executor or execute_sql

    def run(self, question: str):

        chain = SQL_PROMPT | self.llm

        response = chain.invoke({

            "schema": SCHEMA_CONTEXT,

            "question": question

        })

        if response is None:
            raise ValueError(
                "The LLM did not generate valid SQL"
            )

        result = self.execute(response.sql)

        result["question"] = question

        return result


@tool
def query_enterprise_database(question: str) -> dict:
    """
    Answer structured business questions by
    generating and executing validated read-only SQL.
    """

    return SQLAgent().run(question)


if __name__ == "__main__":

    question = input("Business question: ")

    result = SQLAgent().run(question)

    print("\nGenerated SQL:\n", result["sql"])

    print("\nRecords:\n", result["records"])

    print("\nRows:", result["row_count"])