import json
from typing import Callable
from pathlib import Path

from challenge_06.calculator import safe_calculate
from challenge_06.policy_search import search_policies
from challenge_06.store import list_orders_for_customer, query_catalog, query_order, query_stock

TOOL_LOG_PATH = "challenge_06/outputs/tool_calls.jsonl"

GOOD_DESCRIPTIONS: dict[str, str] = {
    "get_order": (
        "Fetch current order status, customer name, SKU, quantity, unit price (INR), days_delayed, "
        "promised_date, and operational notes from the live orders database for an exact order_id (such as 'MS-10422')."
    ),
    "list_customer_orders": (
        "List orders matching a customer_name (such as 'Apex Industries') optionally filtered to orders with "
        "days_delayed >= min_days_delayed. Use this when asked about all delayed or open orders for a customer."
    ),
    "search_catalog": (
        "Search Meridian's product catalog and stock records by keyword/SKU query, optional category filter, "
        "or optional max_price_inr filter. Returns matching SKUs, names, prices, stock counts, and restock ETAs."
    ),
    "check_stock": (
        "Check exact real-time inventory availability, available_qty, stock status ('in_stock', 'backordered', "
        "'restocking_soon'), and restock_eta_days for a specific product SKU (such as 'MS-VLV-0200')."
    ),
    "calculate": (
        "Evaluate exact arithmetic expressions, totals, percentages, and discounts (for example '340 * 1875' or "
        "'12% off 340 * 1875'). Always use this tool instead of guessing arithmetic."
    ),
    "search_policies": (
        "Search Meridian Supply Co.'s policy documents (returns, RMA, refunds, bulk pricing, shipping/SLA, "
        "and dated policy revisions) and return matching passages with citations like [01_returns_and_rma.md#1]."
    ),
}

BAD_DESCRIPTIONS: dict[str, str] = {
    "get_order": "Misc helper for things.",
    "list_customer_orders": "Gets stuff from a list.",
    "search_catalog": "Looks up words maybe.",
    "check_stock": "Checks something or other.",
    "calculate": "Does numbers.",
    "search_policies": "Reads text files.",
}


def build_tool_schemas(bad_descriptions: bool = False) -> list[dict]:
    desc_map = BAD_DESCRIPTIONS if bad_descriptions else GOOD_DESCRIPTIONS
    return [
        {
            "type": "function",
            "function": {
                "name": "get_order",
                "description": desc_map["get_order"],
                "parameters": {
                    "type": "object",
                    "properties": {
                        "order_id": {"type": "string", "description": "Exact order ID, e.g. MS-10422."}
                    },
                    "required": ["order_id"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_customer_orders",
                "description": desc_map["list_customer_orders"],
                "parameters": {
                    "type": "object",
                    "properties": {
                        "customer_name": {"type": "string", "description": "Customer name, e.g. Apex Industries."},
                        "min_days_delayed": {"type": "integer", "description": "Minimum delay in days.", "default": 0},
                    },
                    "required": ["customer_name"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_catalog",
                "description": desc_map["search_catalog"],
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search keyword or SKU."},
                        "filters": {
                            "type": "object",
                            "description": "Optional filters such as category or max_price_inr.",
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
                "name": "check_stock",
                "description": desc_map["check_stock"],
                "parameters": {
                    "type": "object",
                    "properties": {
                        "sku": {"type": "string", "description": "Exact SKU code, e.g. MS-VLV-0200."}
                    },
                    "required": ["sku"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "calculate",
                "description": desc_map["calculate"],
                "parameters": {
                    "type": "object",
                    "properties": {
                        "expression": {"type": "string", "description": "Arithmetic expression, e.g. '12% off 340 * 1875'."}
                    },
                    "required": ["expression"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_policies",
                "description": desc_map["search_policies"],
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Policy topic or question."}
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
        },
    ]


def _run_search_catalog(query: str, filters: dict | None = None) -> dict:
    f = filters or {}
    return query_catalog(
        query=query,
        category=f.get("category"),
        max_price_inr=f.get("max_price_inr"),
        limit=5,
    )


REGISTRY: dict[str, Callable[..., dict]] = {
    "get_order": lambda **kw: query_order(order_id=kw.get("order_id", "")),
    "list_customer_orders": lambda **kw: list_orders_for_customer(
        customer_name=kw.get("customer_name", ""),
        min_days_delayed=kw.get("min_days_delayed", 0),
    ),
    "search_catalog": lambda **kw: _run_search_catalog(query=kw.get("query", ""), filters=kw.get("filters")),
    "check_stock": lambda **kw: query_stock(sku=kw.get("sku", "")),
    "calculate": lambda **kw: safe_calculate(expression=kw.get("expression", "")),
    "search_policies": lambda **kw: search_policies(query=kw.get("query", "")),
}


def _log_tool_call(entry: dict) -> None:
    p = Path(TOOL_LOG_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def execute_tool(name: str, raw_arguments: str | dict | None, debug: bool = False) -> str:
    """
    Validate arguments and execute a tool. Never lets crashes bubble up unhandled;
    returns a structured JSON error payload so the model can recover gracefully.
    """
    if name not in REGISTRY:
        err = {"ok": False, "error": "UNKNOWN_TOOL", "message": f"Tool '{name}' is not available."}
        _log_tool_call({"tool": name, "ok": False, "error": err["error"]})
        return json.dumps(err)

    if isinstance(raw_arguments, dict):
        args = raw_arguments
    else:
        try:
            args = json.loads(raw_arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError("Tool arguments must be a JSON object.")
        except Exception as exc:
            err = {"ok": False, "error": "INVALID_ARGUMENTS", "message": f"Failed to parse JSON arguments: {exc}"}
            _log_tool_call({"tool": name, "ok": False, "error": err["error"]})
            return json.dumps(err)

    try:
        result = REGISTRY[name](**args)
    except Exception as exc:
        result = {"ok": False, "error": "TOOL_EXECUTION_ERROR", "message": str(exc)}

    _log_tool_call({"tool": name, "args": args, "ok": bool(result.get("ok", False))})
    if debug:
        print(f"  [tool] {name}({json.dumps(args)}) -> ok={result.get('ok')}")
    return json.dumps(result)
