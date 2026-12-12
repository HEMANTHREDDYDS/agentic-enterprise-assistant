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