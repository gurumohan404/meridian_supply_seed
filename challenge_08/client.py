import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any
from urllib import error, request

from dotenv import load_dotenv
from openai import OpenAI

from challenge_08.budget import BudgetExceededError, check_budget, get_remaining, record_usage
from challenge_08.server import handle_jsonrpc_message
from challenge_08.store import init_and_seed

load_dotenv()

DEFAULT_SERVERS_CONFIG = Path("challenge_08/servers.json")
MEMORY_FILE = Path("challenge_08/outputs/conversation_memory.json")


def load_servers_config(config_path: Path = DEFAULT_SERVERS_CONFIG) -> dict[str, Any]:
    if not config_path.exists():
        raise FileNotFoundError(f"Servers config not found: {config_path}")
    return json.loads(config_path.read_text(encoding="utf-8"))


def _call_http_server(
    url: str,
    payload: dict[str, Any],
    token: str | None = None,
) -> dict[str, Any]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": str(payload.get("method", "request")),
        "Mcp-Name": str(((payload.get("params") or {}).get("name") or payload.get("method", "request"))),
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = request.Request(url=url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        body_txt = exc.read().decode("utf-8", errors="replace")
        return {"http_status": exc.code, "error": body_txt}


def _call_stdio_server(command: list[str], payload: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        out, _ = proc.communicate(json.dumps(payload) + "\n", timeout=15)
    finally:
        if proc.poll() is None:
            proc.kill()
    for line in (out or "").splitlines():
        s = line.strip()
        if s.startswith("{"):
            return json.loads(s)
    return {"error": "No JSON-RPC response from stdio server"}


def discover_tools_from_config(
    config_path: Path = DEFAULT_SERVERS_CONFIG,
    max_servers: int | None = None,
    token_override: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], int]:
    """
    Dynamically discover tools from configured MCP servers (zero hard-coded business tools).
    Returns (openai_tools, tool_route_map, discovery_payload_bytes).
    """
    init_and_seed()
    cfg = load_servers_config(config_path)
    servers = cfg.get("servers", [])
    if max_servers is not None:
        servers = servers[:max_servers]

    openai_tools: list[dict[str, Any]] = []
    route_map: dict[str, dict[str, Any]] = {}
    total_bytes = 0

    req_msg = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/list",
        "params": {"_meta": {"protocolVersion": "2026-07-28"}},
    }

    for srv in servers:
        srv_name = srv["name"]
        transport = srv.get("transport", "inproc")
        tools_list: list[dict[str, Any]] = []

        if transport == "http":
            tok = token_override or os.getenv(srv.get("token_env", ""), "") or srv.get("token", "")
            resp = _call_http_server(srv["url"], req_msg, token=tok)
            raw_bytes = len(json.dumps(resp).encode("utf-8"))
            total_bytes += raw_bytes
            tools_list = ((resp.get("result") or {}).get("tools")) or []
        elif transport == "stdio":
            resp = _call_stdio_server(srv["command"], req_msg)
            raw_bytes = len(json.dumps(resp).encode("utf-8"))
            total_bytes += raw_bytes
            tools_list = ((resp.get("result") or {}).get("tools")) or []
        else:
            scopes = {"read", "write"}
            if token_override == os.getenv("MERIDIAN_READ_TOKEN", "tok-read-meridian-2026"):
                scopes = {"read"}
            resp = handle_jsonrpc_message(req_msg, token_scopes=scopes, instance_id=srv_name) or {}
            raw_bytes = len(json.dumps(resp).encode("utf-8"))
            total_bytes += raw_bytes
            tools_list = ((resp.get("result") or {}).get("tools")) or []

        for t in tools_list:
            exposed_name = f"{srv_name}__{t['name']}" if len(servers) > 1 else t["name"]
            openai_tools.append({
                "type": "function",
                "function": {
                    "name": exposed_name,
                    "description": f"[{srv_name}] {t.get('description', '')}",
                    "parameters": t.get("inputSchema") or {"type": "object", "properties": {}},
                },
            })
            route_map[exposed_name] = {
                "server": srv,
                "remote_tool": t["name"],
                "token": token_override or os.getenv(srv.get("token_env", ""), "") or srv.get("token", ""),
            }

    return openai_tools, route_map, total_bytes


def invoke_remote_tool(
    exposed_name: str,
    raw_arguments: str | dict | None,
    route_map: dict[str, dict[str, Any]],
) -> tuple[str, int]:
    if exposed_name not in route_map:
        err = json.dumps({"ok": False, "error": "UNKNOWN_DISCOVERED_TOOL", "message": f"Unknown tool '{exposed_name}'."})
        return err, len(err.encode("utf-8"))

    if isinstance(raw_arguments, dict):
        args = raw_arguments
    else:
        try:
            args = json.loads(raw_arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError("Arguments must be JSON object.")
        except Exception as exc:
            err = json.dumps({"ok": False, "error": "BAD_TOOL_ARGS", "message": str(exc)})
            return err, len(err.encode("utf-8"))

    target = route_map[exposed_name]
    srv = target["server"]
    transport = srv.get("transport", "inproc")
    call_msg = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": target["remote_tool"],
            "arguments": args,
            "_meta": {"protocolVersion": "2026-07-28"},
        },
    }

    if transport == "http":
        resp = _call_http_server(srv["url"], call_msg, token=target.get("token"))
    elif transport == "stdio":
        resp = _call_stdio_server(srv["command"], call_msg)
    else:
        scopes = {"read", "write"}
        if target.get("token") == os.getenv("MERIDIAN_READ_TOKEN", "tok-read-meridian-2026"):
            scopes = {"read"}
        resp = handle_jsonrpc_message(call_msg, token_scopes=scopes, instance_id=srv["name"]) or {}

    if "error" in resp and "result" not in resp:
        out_str = json.dumps({"ok": False, "error": "MCP_ERROR", "detail": resp["error"]})
        return out_str, len(out_str.encode("utf-8"))

    content_list = ((resp.get("result") or {}).get("content")) or []
    txt = content_list[0].get("text") if content_list else json.dumps(resp.get("result") or {})
    return txt, len(txt.encode("utf-8"))


def save_memory_turn(user_msg: str, assistant_msg: str) -> None:
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    history: list[dict[str, str]] = []
    if MEMORY_FILE.exists():
        try:
            history = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            history = []
    history.append({"user": user_msg, "assistant": assistant_msg})
    MEMORY_FILE.write_text(json.dumps(history[-12:], indent=2), encoding="utf-8")


def load_memory_turns() -> list[dict[str, str]]:
    if not MEMORY_FILE.exists():
        return []
    try:
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def run_mcp_agent(
    prompt: str,
    model: str | None = None,
    max_steps: int = 8,
    max_tokens: int = 160,
    config_path: Path = DEFAULT_SERVERS_CONFIG,
    max_servers: int | None = None,
    token_override: str | None = None,
    compact_history: bool = False,
    debug: bool = False,
    command_tag: str = "ask",
) -> dict[str, Any]:
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("Missing LLM_API_KEY in .env")
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    active_model = model or os.getenv("LLM_MODEL") or "gpt-4o-mini"

    tools, route_map, disc_bytes = discover_tools_from_config(
        config_path=config_path,
        max_servers=max_servers,
        token_override=token_override,
    )
    approx_schema_tokens = max(1, disc_bytes // 4)
    if debug:
        print(f"  [MCP discovery] {len(tools)} tool(s) across discovered servers (~{approx_schema_tokens} schema tokens)")

    mem = load_memory_turns()
    mem_prefix = ""
    if mem:
        recent_mem = mem[-3:]
        mem_prefix = (
            "Prior session turns:\n"
            + "\n".join(f"- User: {m['user']} | Assistant: {m['assistant'][:120]}" for m in recent_mem)
            + "\n\n"
        )

    system_txt = (
        "You are Desk for Meridian Supply Co. using dynamically discovered MCP tools.\n"
        "Rules:\n"
        "- Call discovered tools rather than guessing order/stock data.\n"
        "- Never repeat an identical tool call with the same arguments.\n"
        "- Keep answers concise and grounded in tool outputs."
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_txt},
        {"role": "user", "content": f"{mem_prefix}Current request: {prompt}"},
    ]

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=45.0, max_retries=0)
    seen_calls: set[str] = set()
    total_tokens = 0
    steps_used = 0
    final_answer = ""

    for step in range(1, max_steps + 1):
        steps_used = step
        check_budget(min_needed=40)

        resp = None
        for attempt in range(1, 4):
            try:
                resp = client.chat.completions.create(
                    model=active_model,
                    messages=messages,
                    tools=tools if tools else None,
                    tool_choice="auto" if tools else None,
                    temperature=0.0,
                    max_tokens=max_tokens,
                )
                break
            except Exception:
                if attempt < 3:
                    time.sleep(2 ** attempt)
                else:
                    raise

        if resp is None:
            break

        in_tok = resp.usage.prompt_tokens if resp.usage else max(25, sum(len(json.dumps(m)) for m in messages) // 4)
        out_tok = resp.usage.completion_tokens if resp.usage else 40
        step_tok = in_tok + out_tok
        total_tokens += step_tok
        record_usage(command_tag, step_tok)

        msg = resp.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []

        if not tool_calls:
            final_answer = (msg.content or "").strip()
            if debug:
                print(f"  [step {step}] FINAL | tokens={step_tok} | remaining={get_remaining():,}")
            break

        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in tool_calls
            ],
        })

        for tc in tool_calls:
            sig = f"{tc.function.name}:{tc.function.arguments}"
            if sig in seen_calls:
                dup_out = json.dumps({"ok": False, "error": "DUPLICATE_CALL", "message": "Duplicate call skipped."})
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": dup_out})
                continue
            seen_calls.add(sig)
            t_res, r_bytes = invoke_remote_tool(tc.function.name, tc.function.arguments, route_map)
            if compact_history and len(t_res) > 220:
                t_res = t_res[:220] + "...(trimmed)"
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": t_res})
            if debug:
                print(f"  [step {step}] {tc.function.name} -> {r_bytes}B | step_tokens={step_tok}")

    if not final_answer and get_remaining() >= 40:
        try:
            synth_msgs = messages[-6:] + [
                {"role": "user", "content": f"Summarize what was done and answer: {prompt}"}
            ]
            s_resp = client.chat.completions.create(
                model=active_model,
                messages=synth_msgs,
                temperature=0.0,
                max_tokens=min(max_tokens, 140),
            )
            s_tok = (s_resp.usage.prompt_tokens + s_resp.usage.completion_tokens) if s_resp.usage else 60
            total_tokens += s_tok
            record_usage(command_tag, s_tok)
            final_answer = (s_resp.choices[0].message.content or "").strip()
        except BudgetExceededError:
            final_answer = f"Stopped due to token budget after {steps_used} step(s)."

    save_memory_turn(prompt, final_answer)
    return {
        "answer": final_answer,
        "steps_used": steps_used,
        "tokens_used": total_tokens,
        "discovered_tools": len(tools),
        "schema_tokens_est": approx_schema_tokens,
        "remaining_budget": get_remaining(),
    }
