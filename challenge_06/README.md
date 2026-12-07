# Challenge 6: Tool calling (10k Token Cap)

- JSON-schema tools (`get_order`, `list_customer_orders`, `search_catalog`, `check_stock`, `calculate`, `search_policies`)
- Multi-round loop supporting parallel tool calls, structured JSON error returns on invalid/missing IDs or bad math, and call logging (`challenge_06/outputs/tool_calls.jsonl`)
- `--bad-descriptions` flag for the Stretch test
- Hard-capped at **10,000 tokens** via `challenge_06/budget.py`
