import argparse
import json
from pathlib import Path
import sys
from urllib import error, request

from challenge_08.budget import BudgetExceededError, get_remaining, print_status, reset_budget
from challenge_08.client import DEFAULT_SERVERS_CONFIG, discover_tools_from_config, run_mcp_agent
from challenge_08.http_transport import DEFAULT_READ_TOKEN, DEFAULT_WRITE_TOKEN, serve_http
from challenge_08.server import handle_jsonrpc_message, run_stdio_loop
from challenge_08.store import init_and_seed


def cmd_seed(args: argparse.Namespace) -> None:
    info = init_and_seed(catalog_csv=args.catalog_csv)
    print(f"Seeded C8 DB at {info['db_path']} (catalog={info['catalog_seeded']}, orders={info['orders_seeded']}).")


def cmd_serve_stdio(args: argparse.Namespace) -> None:
    scopes = {"read", "write"} if args.scope == "write" else {"read"}
    run_stdio_loop(token_scopes=scopes, instance_id="meridian-ops-stdio")


def cmd_serve_http(args: argparse.Namespace) -> None:
    serve_http(host=args.host, port=args.port, instance_id=args.instance_id)


def cmd_auth_check(args: argparse.Namespace) -> None:
    url = args.url
    payload = {
        "jsonrpc": "2.0",
        "id": 99,
        "method": "tools/call",
        "params": {
            "name": "draft_delay_apology",
            "arguments": {"to": "ops@apex.example", "order_id": "MS-10422", "message": "Test draft"},
            "_meta": {"protocolVersion": "2026-07-28"},
        },
    }
    for label, tok in [("unauthenticated", None), ("read-only token", args.read_token), ("write token", args.write_token)]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2026-07-28",
            "Mcp-Method": "tools/call",
            "Mcp-Name": "draft_delay_apology",
        }
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        req = request.Request(url=url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        try:
            with request.urlopen(req, timeout=10) as resp:
                print(f"  [{label}] HTTP {resp.status} -> {resp.read().decode('utf-8')[:160]}")
        except error.HTTPError as exc:
            print(f"  [{label}] HTTP {exc.code} -> {exc.read().decode('utf-8')[:160]}")


def cmd_ask(args: argparse.Namespace) -> None:
    out = run_mcp_agent(
        prompt=args.prompt,
        model=args.model,
        max_steps=args.max_steps,
        max_tokens=args.max_tokens,
        config_path=args.config,
        max_servers=args.max_servers,
        token_override=args.token,
        compact_history=args.compact,
        debug=args.debug,
        command_tag=args.tag,
    )
    print(f"\n{out['answer']}\n")
    print(
        f"[steps={out['steps_used']}, tokens={out['tokens_used']}, discovered_tools={out['discovered_tools']}, "
        f"schema_tokens_est={out['schema_tokens_est']}, remaining_budget={out['remaining_budget']:,}]"
    )


def cmd_discover_stat(args: argparse.Namespace) -> None:
    tools, _, total_bytes = discover_tools_from_config(config_path=args.config, max_servers=args.servers)
    est_tokens = max(1, total_bytes // 4)
    print(f"Servers={args.servers or 'all'} | Tools discovered={len(tools)} | Payload={total_bytes}B | Est schema tokens={est_tokens}")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m challenge_08.cli",
        description="Challenge 8: MCP server & client (spec 2026-07-28, 10k Token Cap)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("seed", help="Seed Challenge 8 SQLite DB")
    p_seed.add_argument("--catalog-csv", type=Path, default=Path("data/catalog.csv"))

    p_stdio = sub.add_parser("serve-stdio", help="Run stateless MCP server over stdio")
    p_stdio.add_argument("--scope", choices=["read", "write"], default="write")

    p_http = sub.add_parser("serve-http", help="Run stateless Streamable HTTP MCP server (2026-07-28)")
    p_http.add_argument("--host", default="127.0.0.1")
    p_http.add_argument("--port", type=int, default=8081)
    p_http.add_argument("--instance-id", default="meridian-ops-http-1")

    p_auth = sub.add_parser("auth-check", help="Verify unauth (401), read-only (403 on write), and write (200)")
    p_auth.add_argument("--url", default="http://127.0.0.1:8081/mcp")
    p_auth.add_argument("--read-token", default=DEFAULT_READ_TOKEN)
    p_auth.add_argument("--write-token", default=DEFAULT_WRITE_TOKEN)

    p_disc = sub.add_parser("discover-stat", help="Measure discovered tools & pre-prompt schema token size")
    p_disc.add_argument("--config", type=Path, default=DEFAULT_SERVERS_CONFIG)
    p_disc.add_argument("--servers", type=int, default=None)

    p_ask = sub.add_parser("ask", help="Run MCP client agent using discovered tools")
    p_ask.add_argument("prompt", type=str)
    p_ask.add_argument("--model", type=str, default=None)
    p_ask.add_argument("--max-steps", type=int, default=6)
    p_ask.add_argument("--max-tokens", type=int, default=150)
    p_ask.add_argument("--config", type=Path, default=DEFAULT_SERVERS_CONFIG)
    p_ask.add_argument("--max-servers", type=int, default=None)
    p_ask.add_argument("--token", type=str, default=None)
    p_ask.add_argument("--compact", action="store_true", help="Trim large raw tool JSON payloads in history")
    p_ask.add_argument("--tag", type=str, default="ask")
    p_ask.add_argument("--debug", action="store_true")

    p_bud = sub.add_parser("budget", help="Show or reset 10,000-token budget")
    p_bud.add_argument("--reset", action="store_true")
    p_bud.add_argument("--limit", type=int, default=10000)

    args = parser.parse_args()
    try:
        if args.cmd == "seed":
            cmd_seed(args)
        elif args.cmd == "serve-stdio":
            cmd_serve_stdio(args)
        elif args.cmd == "serve-http":
            cmd_serve_http(args)
        elif args.cmd == "auth-check":
            cmd_auth_check(args)
        elif args.cmd == "discover-stat":
            cmd_discover_stat(args)
        elif args.cmd == "ask":
            cmd_ask(args)
        elif args.cmd == "budget":
            if args.reset:
                reset_budget(limit=args.limit)
                print(f"Budget reset to 0 / {args.limit:,}.")
            print_status()
    except BudgetExceededError as exc:
        print(f"\n[BUDGET STOP] {exc}", file=sys.stderr)
        print_status()
        sys.exit(2)


if __name__ == "__main__":
    main()
