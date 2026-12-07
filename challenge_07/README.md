# Challenge 7: The agent loop, from scratch (10k Token Cap)

- Custom multi-step tool loop (`challenge_07/agent.py`) with max-steps, 10k token budget, wall-clock timeout, and duplicate-call loop detection.
- Safe write tool `draft_email(to, subject, body)` writing drafts to `challenge_07/outputs/outbox/` (never sends external mail).
- Agentic RAG tool `search_policies(query)` + SQLite operational store (`orders`, `stock`, `shipments`) + safe calculator.
- Per-step readable trace (`challenge_07/outputs/agent_trace.jsonl`) and optional `--todo` planning tool.
