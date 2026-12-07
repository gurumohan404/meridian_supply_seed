import ast
import operator

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_node(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise ZeroDivisionError("Division by zero in expression.")
        if isinstance(node.op, ast.Pow) and abs(right) > 12:
            raise ValueError("Exponent too large in expression.")
        return _BIN_OPS[type(node.op)](left, right)
    raise ValueError(f"Unsupported expression construct: {type(node).__name__}")


def safe_calculate(expression: str) -> dict:
    """
    Safely evaluate arithmetic expressions (supports percentages like '12%' or '12% off 340 * 1875').
    Never uses eval().
    """
    if not isinstance(expression, str) or not expression.strip():
        return {"ok": False, "error": "EMPTY_EXPRESSION", "message": "Provide a non-empty math expression."}

    expr = expression.strip().replace("₹", "").replace(",", "")

    # Support "<pct>% off <base_expr>" cleanly
    import re
    off_match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*%\s+off\s+(.+?)\s*", expr, flags=re.IGNORECASE)
    if off_match:
        pct = float(off_match.group(1))
        base_res = safe_calculate(off_match.group(2))
        if not base_res["ok"]:
            return base_res
        subtotal = base_res["result"]
        discount_amt = subtotal * (pct / 100.0)
        final_amt = subtotal - discount_amt
        return {
            "ok": True,
            "expression": expression,
            "subtotal": round(subtotal, 4),
            "discount_percent": pct,
            "discount_amount": round(discount_amt, 4),
            "result": round(final_amt, 4),
        }

    # Replace standalone percentages like "12%" with "(12 / 100)"
    expr_norm = re.sub(r"([0-9]+(?:\.[0-9]+)?)\s*%", r"(\1/100)", expr)

    try:
        tree = ast.parse(expr_norm, mode="eval")
        val = _eval_node(tree)
        rounded = int(val) if float(val).is_integer() else round(float(val), 4)
        return {"ok": True, "expression": expression, "parsed_expr": expr_norm, "result": rounded}
    except Exception as exc:
        return {"ok": False, "error": "INVALID_MATH", "message": str(exc)}
