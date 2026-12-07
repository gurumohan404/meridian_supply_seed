from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

from challenge_08.store import check_stock, get_order, init_and_seed, list_policy_resources, search_catalog

MCP_PROTOCOL_VERSION = "2026-07-28"
OUTBOX_DIR = Path("challenge_08/outputs/outbox")

TOOL_SCOPES: dict[str, str] = {
    "get_order": "read",
    "search_catalog": "read",
    "check_stock": "read",
    "draft_delay_apology": "write",
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_order",
        "description": "Read order details (customer, SKU, qty, price, status, days_delayed, promised_date, notes) by order_id.",
        "required_scope": "read",
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
        },
        "inputSchema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "Order ID, e.g. MS-10422"}
            },
            "required": ["order_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_catalog",
        "description": "Search catalog SKUs by keyword, optional category, or max_price_inr.",
        "required_scope": "read",
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
        },
        "inputSchema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "category": {"type": "string"},
                "max_price_inr": {"type": "number"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "check_stock",
        "description": "Read live inventory quantity, status, and restock_eta_days for a SKU.",
        "required_scope": "read",
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
        },
        "inputSchema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {
                "sku": {"type": "string", "description": "Product SKU, e.g. MS-VLV-0200"}
            },
            "required": ["sku"],
            "additionalProperties": False,
        },
    },
    {
        "name": "draft_delay_apology",
        "description": "Write tool: save a delay apology draft to outbox/ citing policy rules (does not send email).",
        "required_scope": "write",
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
        },
        "inputSchema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "order_id": {"type": "string"},
                "policy_citation": {"type": "string"},
                "message": {"type": "string"},
            },
            "required": ["to", "order_id", "message"],
            "additionalProperties": False,
        },
    },
]

PROMPT_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "delay_apology",
        "description": "Draft a customer delay apology referencing order delay, stock status, and policy citation.",
        "arguments": [
            {"name": "customer_name", "required": True},
            {"name": "order_id", "required": True},
            {"name": "days_delayed", "required": True},
            {"name": "policy_citation", "required": False},
        ],
    }
]


def _draft_delay_apology_impl(to: str, order_id: str, message: str, policy_citation: str = "[01_returns_and_rma.md#1]") -> dict:
    if not to.strip() or not order_id.strip() or not message.strip():
        return {"ok": False, "error": "INVALID_DRAFT", "message": "to, order_id, and message are required."}
    OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    safe_oid = re.sub(r"[^A-Za-z0-9_-]+", "_", order_id.strip())
    path = OUTBOX_DIR / f"apology_{ts}_{safe_oid}.json"
    record = {
        "status": "saved_draft_only",
        "to": to.strip(),
        "order_id": order_id.strip().upper(),
        "policy_citation": policy_citation.strip(),
        "message": message.strip(),
    }
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return {"ok": True, "draft_file": str(path), "draft": record}


def authorize_scope(token_scopes: set[str], required_scope: str) -> tuple[bool, str]:
    if required_scope == "read" and ("read" in token_scopes or "write" in token_scopes):
        return True, "ok"
    if required_scope == "write" and "write" in token_scopes:
        return True, "ok"
    return False, f"Insufficient scope: requires '{required_scope}', token grants {sorted(token_scopes)}."


def invoke_tool_structured(name: str, arguments: dict[str, Any], token_scopes: set[str] | None = None) -> dict[str, Any]:
    scopes = token_scopes if token_scopes is not None else {"read", "write"}
    tool_meta = next((t for t in TOOL_DEFINITIONS if t["name"] == name), None)
    if not tool_meta:
        return {"ok": False, "error": "UNKNOWN_TOOL", "message": f"Unknown tool '{name}'."}

    req_scope = tool_meta.get("required_scope", "read")
    allowed, reason = authorize_scope(scopes, req_scope)
    if not allowed:
        return {"ok": False, "error": "FORBIDDEN_SCOPE", "message": reason}

    if name == "get_order":
        return get_order(str(arguments.get("order_id", "")))
    if name == "search_catalog":
        return search_catalog(
            query=str(arguments.get("query", "")),
            category=arguments.get("category"),
            max_price_inr=arguments.get("max_price_inr"),
        )
    if name == "check_stock":
        return check_stock(str(arguments.get("sku", "")))
    if name == "draft_delay_apology":
        return _draft_delay_apology_impl(
            to=str(arguments.get("to", "")),
            order_id=str(arguments.get("order_id", "")),
            message=str(arguments.get("message", "")),
            policy_citation=str(arguments.get("policy_citation", "[01_returns_and_rma.md#1]")),
        )
    return {"ok": False, "error": "UNHANDLED_TOOL", "message": f"No handler for '{name}'."}


def render_prompt(name: str, args: dict[str, str]) -> dict[str, Any]:
    if name != "delay_apology":
        raise ValueError(f"Unknown prompt '{name}'")
    cust = args.get("customer_name", "Customer")
    oid = args.get("order_id", "MS-10422")
    days = args.get("days_delayed", "7")
    cit = args.get("policy_citation", "[01_returns_and_rma.md#1]")
    return {
        "description": "Apology template for delayed orders",
        "messages": [
            {
                "role": "user",
                "content": {
                    "type": "text",
                    "text": (
                        f"Draft a concise apology to {cust} regarding order {oid} "
                        f"(delayed {days} days), check SKU stock, and cite {cit}."
                    ),
                },
            }
        ],
    }


def handle_jsonrpc_message(
    msg: dict[str, Any],
    token_scopes: set[str] | None = None,
    instance_id: str = "meridian-ops-1",
) -> dict[str, Any] | None:
    msg_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}
    meta = params.get("_meta") or {}
    proto_ver = meta.get("protocolVersion") or MCP_PROTOCOL_VERSION

    if msg_id is None:
        return None

    def ok(result: dict[str, Any]) -> dict[str, Any]:
        result["_meta"] = {"protocolVersion": proto_ver, "servedBy": instance_id, "stateless": True}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def err(code: int, message: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            payload["data"] = data
        return {"jsonrpc": "2.0", "id": msg_id, "error": payload}

    if method == "initialize":
        client_proto = params.get("protocolVersion") or meta.get("protocolVersion") or MCP_PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": client_proto,
                "serverInfo": {"name": "meridian-ops", "version": "0.8.0"},
                "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
                "_meta": {"protocolVersion": client_proto, "servedBy": instance_id, "stateless": True},
            },
        }

    if method == "server/discover":
        return ok({
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "serverInfo": {"name": "meridian-ops", "version": "0.8.0"},
            "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
        })

    if method == "tools/list":
        return ok({
            "tools": TOOL_DEFINITIONS,
            "ttlMs": 30000,
            "cacheScope": "public",
        })

    if method == "tools/call":
        t_name = str(params.get("name", ""))
        t_args = params.get("arguments") or {}
        if not isinstance(t_args, dict):
            return err(-32602, "Invalid tool arguments: expected object")
        structured = invoke_tool_structured(t_name, t_args, token_scopes=token_scopes)
        is_err = not bool(structured.get("ok", False))
        return ok({
            "content": [{"type": "text", "text": json.dumps(structured)}],
            "structuredContent": structured,
            "isError": is_err,
        })

    if method == "resources/list":
        res_items = [
            {
                "uri": r["uri"],
                "name": r["name"],
                "mimeType": "text/markdown",
                "annotations": {"effectiveDate": r["effective_date"]},
            }
            for r in list_policy_resources()
        ]
        return ok({"resources": res_items, "ttlMs": 60000, "cacheScope": "public"})

    if method == "resources/read":
        uri = str(params.get("uri", ""))
        for r in list_policy_resources():
            if r["uri"] == uri:
                return ok({
                    "contents": [{"uri": uri, "mimeType": "text/markdown", "text": r["text"]}],
                    "ttlMs": 60000,
                    "cacheScope": "public",
                })
        return err(-32602, f"Resource not found: {uri}")

    if method == "prompts/list":
        return ok({"prompts": PROMPT_DEFINITIONS})

    if method == "prompts/get":
        p_name = str(params.get("name", ""))
        p_args = params.get("arguments") or {}
        try:
            rendered = render_prompt(p_name, {str(k): str(v) for k, v in p_args.items()})
            return ok(rendered)
        except Exception as exc:
            return err(-32602, str(exc))

    return err(-32601, f"Method not found: {method}")


def run_stdio_loop(token_scopes: set[str] | None = None, instance_id: str = "meridian-ops-stdio") -> None:
    import sys
    init_and_seed()
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
            resp = handle_jsonrpc_message(msg, token_scopes=token_scopes, instance_id=instance_id)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
        except Exception as exc:
            err_resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
