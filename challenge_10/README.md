# Challenge 10: Build the harness (10k Token Cap)

- Permissions (`read-only`, `ask-on-write`, `auto`) with refund thresholds (> ₹5,000 ask, > ₹10,000 deny) and write gates.
- Pre-tool, post-tool, and on-stop/self-verification hooks (`audit_hook.jsonl`).
- Isolated sandbox Python runner (`run_sandbox_python`) blocking home-directory reads and outbound network sockets.
- Folder-based skills (`skills/delay-apology/SKILL.md`, `skills/monthly-order-report/SKILL.md`) with one-line discovery and zero code changes when removed.
- Project instructions (`AGENTS.md`) and JSONL session logs with `--resume <id>`, hard-capped at **10,000 tokens**.
