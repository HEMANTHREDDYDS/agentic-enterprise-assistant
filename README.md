## Retrieval-Augmented Generation

The enterprise assistant implements a local RAG
pipeline using Sentence Transformers, PostgreSQL,
pgvector and Ollama.

### Features

- TXT and PDF document ingestion
- Recursive document chunking
- 384-dimensional semantic embeddings
- Cosine similarity search
- HNSW vector indexing
- Source-grounded answer generation
- Restricted read-only database access
- Retrieval evaluation using Hit Rate, Recall and MRR
- Automated integration testing

## Multi-Agent Business Intelligence

The system implements five specialist components:

- Research Agent: enterprise RAG retrieval.
- SQL Agent: secure natural language-to-SQL.
- Analytics Agent: deterministic business KPI analysis.
- Reporting Agent: structured executive reporting.
- Validation Agent: metric and evidence verification.

### Security and Reliability

- SQL abstract syntax tree validation
- Approved table and function allowlists
- Read-only PostgreSQL credentials
- Query timeouts and result limits
- Structured Pydantic outputs
- Automated report validation
- PDF and Markdown report generation

## Agentic AI Orchestration

The enterprise assistant uses LangGraph to
coordinate multiple specialist AI agents.

### Features

- LLM-based autonomous task planning
- Supervisor-based agent orchestration
- Dynamic conditional routing
- Shared workflow state
- Secure natural language-to-SQL
- RAG-based enterprise policy retrieval
- Deterministic business analytics
- Automated report generation
- Evidence-based report validation
- Self-correction and bounded retries
- In-memory workflow checkpointing
- Execution logging and observability

### Architecture

![LangGraph Architecture](docs/langgraph_architecture.png)

### Run the Assistant

python -m workflows.run_agent

### Run Automated Tests

python -m pytest tests/ -v
