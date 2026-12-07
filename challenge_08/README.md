# Challenge 8: MCP (Spec 2026-07-28, 10k Token Cap)

- Stateless `meridian-ops` MCP server (`challenge_08/server.py` & `challenge_08/http_transport.py`) targeting MCP revision `2026-07-28` (no session handshake required; every request self-contained; supports `stdio` and stateless Streamable HTTP `POST /mcp`).
- Bearer token auth with per-tool `read` and `write` scopes (`get_order`, `search_catalog`, `check_stock` = `read`; `draft_delay_apology` = `write`).
- Tool annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`) + structured outputs + policy resources (`policy://...`) + `delay_apology` prompt.
- Config-driven MCP client (`challenge_08/client.py`, `challenge_08/servers.json`) with zero hard-coded business tools, persistent memory across restarts, and a hard **10,000-token** budget cap.
