# Challenge 9: Context engineering and memory (10k Token Cap)

- Step budget meter (`step_meter.jsonl`) breaking down system, tools, history, and tool-result token estimates.
- Tool-result hygiene (spilling large payloads to `challenge_09/outputs/tool_blobs/` with paginated `read_tool_blob`).
- Context compaction preserving step-1 goal, IDs, and decisions while clearing stale tool outputs and reading `notes.md`.
- Tools on demand (`tool_search` across 50+ schemas), per-customer memory (`customer_memory.json`) with forbidden-secret checks, and a hard **10,000-token** budget cap.
