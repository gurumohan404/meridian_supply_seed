# Challenge 5: Advanced RAG, measured (10k Token Cap)

- Structure-aware chunking (headings, whole tables, `[Doc | Section | Effective]` headers)
- Hybrid search (dense pgvector + Postgres FTS/BM25-style ranking merged via Reciprocal Rank Fusion)
- Reranking (CrossEncoder top-20 -> top-5 with deterministic lexical fallback)
- Query rewriting for follow-up questions
- Metadata preference for latest `effective_date`
- 40-item golden set + ablation table (`Recall@5`, `MRR`, `Faithfulness`) strictly capped at 10,000 tokens.
