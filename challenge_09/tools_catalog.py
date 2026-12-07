import csv
import json
from pathlib import Path
from typing import Any, Callable

from challenge_09.calculator import safe_calculate
from challenge_09.context_mgr import customer_memory_op, read_tool_blob, write_scratchpad
from challenge_09.store import check_stock, get_order, list_test_orders


def _search_catalog_csv(query: str, catalog_csv: Path = Path("data/catalog.csv"), limit: int = 5) -> dict:
    q = (query or "").strip().lower()
    if not catalog_csv.exists():
        return {"ok": False, "error": "CATALOG_MISSING", "message": f"{catalog_csv} not found."}
    matches = []
    with catalog_csv.open(encoding="utf-8", errors="replace") as f:
        for row in csv.DictReader(f):
            blob = " ".join(str(v or "") for v in row.values()).lower()
            if not q or q in blob:
                matches.append(row)
                if len(matches) >= max(1, min(int(limit), 10)):
                    break
    return {"ok": True, "query": query, "count": len(matches), "matches": matches}


# Large catalog of 52 tool entries so 'tools on demand' (tool_search) can load subsets lazily
_EXTRA_50_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": f"ops_diagnostic_{i:02d}",
            "description": f"Read-only diagnostic probe #{i:02d} for warehouse telemetry, carrier lanes, or audit checks.",
            "parameters": {
                "type": "object",
                "properties": {"target": {"type": "string", "description": "Target ID or code"}},
                "required": ["target"],
                "additionalProperties": False,
            },
        },
    }
    for i in range(1, 51)
]

CORE_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "tool_search",
            "description": "Search and load matching tool definitions on demand by keyword (avoids dumping 50+ schemas upfront).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keyword such as 'order', 'stock', 'catalog', 'memory', 'note', 'math'"}
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Read order record (customer_name, sku, qty, unit_price_inr, status, days_delayed, promised_date, notes, is_test) by order_id.",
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
            "name": "check_stock",
            "description": "Check stock availability, available_qty, restock_eta_days, and status for a SKU.",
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
            "description": "Search product catalog rows in data/catalog.csv by keyword.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 5},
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
            "description": "Evaluate exact arithmetic or discount expressions.",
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
            "name": "update_scratchpad",
            "description": "Update notes.md scratchpad with progress, decisions, and open IDs so it survives compaction.",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string"},
                    "mode": {"type": "string", "enum": ["append", "overwrite"], "default": "append"},
                },
                "required": ["content"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "customer_memory",
            "description": "Read, write, or update per-customer long-term memory (e.g. preferred courier). Never stores secrets/credentials.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["read", "write", "update"]},
                    "customer_name": {"type": "string"},
                    "key": {"type": "string", "default": "preferences"},
                    "value": {"type": "string", "default": ""},
                },
                "required": ["action", "customer_name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_tool_blob",
            "description": "Read a paginated slice from a spilled large tool output file handle.",
            "parameters": {
                "type": "object",
                "properties": {
                    "handle": {"type": "string"},
                    "page": {"type": "integer", "default": 1},
                },
                "required": ["handle"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_test_orders",
            "description": "Read-only listing of synthetic test orders (is_test=1 or MS-TEST-*) before any human approval.",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
]

ALL_50_PLUS_SCHEMAS: list[dict[str, Any]] = CORE_TOOL_SCHEMAS + _EXTRA_50_TOOLS


def total_catalog_count() -> int:
    return len(ALL_50_PLUS_SCHEMAS)


def search_tool_schemas(query: str) -> dict[str, Any]:
    q = (query or "").strip().lower()
    if not q:
        return {"ok": True, "matched_count": 0, "tools": []}
    matched = []
    for t in ALL_50_PLUS_SCHEMAS:
        fn = t["function"]
        blob = f"{fn['name']} {fn['description']}".lower()
        if q in blob:
            matched.append(fn["name"])
    return {
        "ok": True,
        "query": query,
        "matched_count": len(matched),
        "loaded_tools": matched[:8],
    }


def get_schemas_by_names(names: set[str]) -> list[dict[str, Any]]:
    # Always keep tool_search available so the model can load more on demand
    wanted = names | {"tool_search"}
    return [t for t in ALL_50_PLUS_SCHEMAS if t["function"]["name"] in wanted]


def _extra_diag_handler(tool_name: str, target: str) -> dict:
    return {"ok": True, "probe": tool_name, "target": target or "default", "status": "nominal"}


def execute_c9_tool(name: str, raw_args: str | dict | None, loaded_names: set[str]) -> tuple[str, dict[str, Any] | None]:
    if isinstance(raw_args, dict):
        args = raw_args
    else:
        try:
            args = json.loads(raw_args or "{}")
            if not isinstance(args, dict):
                raise ValueError("Arguments must be a JSON object.")
        except Exception as exc:
            return json.dumps({"ok": False, "error": "BAD_ARGS", "message": str(exc)}), None

    if name == "tool_search":
        q = str(args.get("query", ""))
        res = search_tool_schemas(q)
        newly_loaded: list[str] = []
        for t in ALL_50_PLUS_SCHEMAS:
            fn_name = t["function"]["name"]
            if q.lower() in f"{fn_name} {t['function']['description']}".lower():
                if fn_name not in loaded_names:
                    loaded_names.add(fn_name)
                    newly_loaded.append(fn_name)
        res["newly_activated_count"] = len(newly_loaded)
        res["newly_activated"] = newly_loaded[:8]
        return json.dumps(res), None

    if name == "get_order":
        return json.dumps(get_order(str(args.get("order_id", "")))), None
    if name == "check_stock":
        return json.dumps(check_stock(str(args.get("sku", "")))), None
    if name == "search_catalog":
        return json.dumps(_search_catalog_csv(str(args.get("query", "")), limit=int(args.get("limit", 5)))), None
    if name == "calculate":
        return json.dumps(safe_calculate(str(args.get("expression", "")))), None
    if name == "update_scratchpad":
        return json.dumps(write_scratchpad(str(args.get("content", "")), mode=str(args.get("mode", "append")))), None
    if name == "customer_memory":
        return json.dumps(
            customer_memory_op(
                action=str(args.get("action", "read")),
                customer_name=str(args.get("customer_name", "")),
                key=str(args.get("key", "preferences")),
                value=str(args.get("value", "")),
            )
        ), None
    if name == "read_tool_blob":
        return json.dumps(read_tool_blob(handle=str(args.get("handle", "")), page=int(args.get("page", 1)))), None
    if name == "list_test_orders":
        return json.dumps(list_test_orders()), None
    if name.startswith("ops_diagnostic_"):
        return json.dumps(_extra_diag_handler(name, str(args.get("target", "")))), None

    return json.dumps({"ok": False, "error": "UNKNOWN_TOOL", "message": f"Tool '{name}' is not registered."}), None
