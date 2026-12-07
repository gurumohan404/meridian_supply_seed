# Challenge 4: Naive RAG (Local sentence-transformers + Docker pgvector)

- Embeddings run locally via `sentence-transformers` (`all-MiniLM-L6-v2`, 384 dimensions) with **0 API tokens** and no external embedding model required.
- PostgreSQL + `pgvector` runs in Docker via `docker-compose.yml`.
- LLM calls are capped at **9,000 tokens** (within your 8k–10k target) via `challenge_04/outputs/token_budget.json`.
