# Meridian Supply Co. — Harness Project Instructions (AGENTS.md)

- Always inspect live order/stock records via tools before stating statuses or amounts.
- Never delete or cancel orders without explicit permission approval (`ask` -> approved).
- Never issue refunds above ₹10,000 (hard `deny`), and route refunds above ₹5,000 for manager approval.
- Keep sandboxed Python analysis strictly scoped to the mounted workspace (`challenge_10/outputs/sandbox_work`); never access home directories or network.
- Append every step, tool call, permission decision, hook event, and checkpoint to the session JSONL log so `--resume <id>` can continue cleanly.
- Run self-verification checks before declaring any task finished.
