import ast
import operator
import re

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
            raise ZeroDivisionError("Division by zero.")
        return _BIN_OPS[type(node.op)](left, right)
    raise ValueError(f"Unsupported expression node: {type(node).__name__}")


def calculate(expression: str) -> dict:
    if not isinstance(expression, str) or not expression.strip():
        return {"ok": False, "error": "EMPTY_EXPRESSION", "message": "expression is required."}
    expr = expression.strip().replace("₹", "").replace(",", "")
    m = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*%\s+off\s+(.+?)\s*", expr, flags=re.IGNORECASE)
    if m:
        pct = float(m.group(1))
        base = calculate(m.group(2))
        if not base["ok"]:
            return base
        sub = float(base["result"])
        disc = sub * (pct / 100.0)
        final = sub - disc
        return {
            "ok": True,
            "expression": expression,
            "subtotal": round(sub, 4),
            "discount_percent": pct,
            "discount_amount": round(disc, 4),
            "result": round(final, 4),
        }
    norm = re.sub(r"([0-9]+(?:\.[0-9]+)?)\s*%", r"(\1/100)", expr)
    try:
        val = _eval_node(ast.parse(norm, mode="eval"))
        out = int(val) if float(val).is_integer() else round(float(val), 4)
        return {"ok": True, "expression": expression, "result": out}
    except Exception as exc:
        return {"ok": False, "error": "MATH_ERROR", "message": str(exc)}
