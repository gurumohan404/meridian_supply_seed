from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Callable

from challenge_07.calculator import calculate
from challenge_07.policy_search import search_policies
from challenge_07.store import check_stock, get_order, get_shipment_status, list_customer_orders, search_catalog

OUTBOX_DIR = Path("challenge_07/outputs/outbox")
TODO_FILE = Path("challenge_07/outputs/todos.json")
TRACE_LOG = Path("challenge_07/outputs/agent_trace.jsonl")


def draft_email(to: str, subject: str, body: str) -> dict:
    """
    Safe write tool: saves email draft to challenge_07/outputs/outbox/ and NEVER sends anything externally.
    """
    if not (to or "").strip() or not (subject or "").strip() or not (body or "").strip():
        return {"ok": False, "error": "MISSING_EMAIL_FIELDS", "message": "to, subject, and body are required."}

    OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    safe_to = re.sub(r"[^a-zA-Z0-9_.-]+", "_", to.strip())[:40]
    filename = OUTBOX_DIR / f"draft_{ts}_{safe_to}.json"

    payload = {
        "status": "draft_saved_only_not_sent",
        "saved_at_utc": datetime.now(timezone.utc).isoformat(),
        "to": to.strip(),
        "subject": subject.strip(),
        "body": body.strip(),
    }
    filename.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return {"ok": True, "draft_path": str(filename), "sent": False, "summary": f"Draft saved for {to.strip()}."}


def manage_todo(action: str, item: str | None = None, index: int | None = None) -> dict:
    """
    Todo-list planning tool (Stretch): add, done, or list tasks to plan multi-step work.
    """
    TODO_FILE.parent.mkdir(parents=True, exist_ok=True)
    todos: list[dict] = []
    if TODO_FILE.exists():
        try:
            todos = json.loads(TODO_FILE.read_text(encoding="utf-8"))
        except Exception:
            todos = []

    act = (action or "").strip().lower()
    if act == "list":
        return {"ok": True, "todos": todos}
    if act == "add":
        if not (item or "").strip():
            return {"ok": False, "error": "EMPTY_ITEM", "message": "item is required for action='add'."}
        todos.append({"task": item.strip(), "done": False})
        TODO_FILE.write_text(json.dumps(todos, indent=2), encoding="utf-8")
        return {"ok": True, "added": item.strip(), "count": len(todos), "todos": todos}
    if act == "done":
        if index is None or index < 1 or index > len(todos):
            return {"ok": False, "error": "INVALID_INDEX", "message": "Provide a valid 1-based todo index."}
        todos[index - 1]["done"] = True
        TODO_FILE.write_text(json.dumps(todos, indent=2), encoding="utf-8")
        return {"ok": True, "completed": todos[index - 1]["task"], "todos": todos}
    return {"ok": False, "error": "INVALID_ACTION", "message": "Use action='add', 'done', or 'list'."}


TOOL_SCHEMAS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Fetch order details (customer, SKU, qty, price, status, days_delayed, promised_date, notes) by order_id.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_customer_orders",
            "description": "List orders for a customer_name optionally filtered by minimum days_delayed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_name": {"type": "string"},
                    "min_days_delayed": {"type": "integer", "default": 0},
                },
                "required": ["customer_name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_stock",
            "description": "Check live stock availability, available_qty, status, and restock_eta_days for a SKU.",
            "parameters": {
                "type": "object",
                "properties": {"sku": {"type": "string"}},
                "required": ["sku"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_catalog",
            "description": "Search catalog items by keyword/SKU with optional filters (category, max_price_inr).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "filters": {
                        "type": "object",
                        "properties": {
                            "category": {"type": "string"},
                            "max_price_inr": {"type": "number"},
                        },
                        "additionalProperties": False,
                    },
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate",
            "description": "Evaluate exact arithmetic or percentage discounts (e.g. '12% off 340 * 1875').",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_policies",
            "description": "Agentic RAG retrieval tool over Meridian policy markdown docs; returns cited policy clauses.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_shipment_status",
            "description": "Fetch carrier shipment tracking status and ETA for an order_id.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_email",
            "description": "Save an email draft to outbox/ without sending it externally.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["to", "subject", "body"],
                "additionalProperties": False,
            },
        },
    },
]

TODO_TOOL_SCHEMA: dict = {
    "type": "function",
    "function": {
        "name": "manage_todo",
        "description": "Maintain a step plan todo list (action: 'add', 'done', or 'list').",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["add", "done", "list"]},
                "item": {"type": "string"},
                "index": {"type": "integer"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
}


def get_schemas(use_todo: bool = False) -> list[dict]:
    return TOOL_SCHEMAS + ([TODO_TOOL_SCHEMA] if use_todo else [])


REGISTRY: dict[str, Callable[..., dict]] = {
    "get_order": lambda **kw: get_order(order_id=kw.get("order_id", "")),
    "list_customer_orders": lambda **kw: list_customer_orders(
        customer_name=kw.get("customer_name", ""),
        min_days_delayed=kw.get("min_days_delayed", 0),
    ),
    "check_stock": lambda **kw: check_stock(sku=kw.get("sku", "")),
    "search_catalog": lambda **kw: search_catalog(query=kw.get("query", ""), filters=kw.get("filters")),
    "calculate": lambda **kw: calculate(expression=kw.get("expression", "")),
    "search_policies": lambda **kw: search_policies(query=kw.get("query", "")),
    "get_shipment_status": lambda **kw: get_shipment_status(order_id=kw.get("order_id", "")),
    "draft_email": lambda **kw: draft_email(
        to=kw.get("to", ""),
        subject=kw.get("subject", ""),
        body=kw.get("body", ""),
    ),
    "manage_todo": lambda **kw: manage_todo(
        action=kw.get("action", ""),
        item=kw.get("item"),
        index=kw.get("index"),
    ),
}


def append_trace(entry: dict) -> None:
    TRACE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with TRACE_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def run_tool(name: str, raw_args: str | dict | None) -> tuple[str, int]:
    """Execute tool safely; return (json_result_string, byte_size)."""
    if name not in REGISTRY:
        res = {"ok": False, "error": "UNKNOWN_TOOL", "message": f"Unknown tool '{name}'."}
        payload = json.dumps(res)
        return payload, len(payload.encode("utf-8"))

    if isinstance(raw_args, dict):
        args = raw_args
    else:
        try:
            args = json.loads(raw_args or "{}")
            if not isinstance(args, dict):
                raise ValueError("Arguments must be a JSON object.")
        except Exception as exc:
            res = {"ok": False, "error": "BAD_JSON_ARGS", "message": str(exc)}
            payload = json.dumps(res)
            return payload, len(payload.encode("utf-8"))

    try:
        res = REGISTRY[name](**args)
    except Exception as exc:
        res = {"ok": False, "error": "TOOL_ERROR", "message": str(exc)}

    payload = json.dumps(res)
    return payload, len(payload.encode("utf-8"))
