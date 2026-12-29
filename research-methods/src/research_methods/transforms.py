"""Fixed numerical rules and a deliberately small arithmetic expression language."""

import ast
import math
import operator
from bisect import bisect_left

_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}


def formula(expression, size):
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, RecursionError) as exc:
        raise ValueError("Invalid arithmetic formula") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > 128:
        raise ValueError("Formula is too large")
    allowed = (
        ast.Expression,
        ast.BinOp,
        ast.UnaryOp,
        ast.UAdd,
        ast.USub,
        ast.Name,
        ast.Load,
        ast.Constant,
        *_OPERATORS,
    )
    for node in nodes:
        if not isinstance(node, allowed):
            raise ValueError("Formula permits only numbers, x1…xN and arithmetic")
        if isinstance(node, ast.Name) and node.id not in {f"x{i + 1}" for i in range(size)}:
            raise ValueError("Unknown formula input alias")
        if isinstance(node, ast.Constant):
            try:
                finite_number = type(node.value) in (int, float) and math.isfinite(
                    float(node.value)
                )
            except OverflowError as exc:
                raise ValueError("Formula constants must be finite numbers") from exc
            if not finite_number:
                raise ValueError("Formula constants must be finite numbers")

    def evaluate(values):
        def visit(n):
            if isinstance(n, ast.Constant):
                return float(n.value)
            if isinstance(n, ast.Name):
                return values[int(n.id[1:]) - 1]
            if isinstance(n, ast.UnaryOp):
                return (-1 if isinstance(n.op, ast.USub) else 1) * visit(n.operand)
            return _OPERATORS[type(n.op)](visit(n.left), visit(n.right))

        return visit(tree.body)

    return evaluate


def numerical_value(kind, value, *, multiplier=1.0, offset=0.0, cutpoints=(), function="ln"):
    """Apply explicit fixed parameters; cutpoint bins include their right endpoint."""
    if kind == "affine":
        return value * multiplier + offset
    if kind == "bin":
        return str(bisect_left(cutpoints, value) + 1)
    if kind != "numeric" or function not in {"ln", "log10"}:
        raise ValueError("Unknown numerical transform")
    return math.log(value) if function == "ln" else math.log10(value)


def composite_value(mode, values, *, weights=()):
    """Combine explicitly aligned numerical inputs with the requested arithmetic rule."""
    values = tuple(values)
    if mode in {"count", "any", "all"} and any(v not in (0, 1) for v in values):
        raise ValueError("binary_inputs_required")
    if mode == "weighted_mean":
        weights = tuple(weights)
        total = math.fsum(v * w for v, w in zip(values, weights, strict=True))
        return total / math.fsum(weights)
    if mode in {"sum", "count", "mean"}:
        return math.fsum(values) / (len(values) if mode == "mean" else 1)
    if mode == "any":
        return "1" if any(values) else "0"
    if mode == "all":
        return "1" if all(values) else "0"
    raise ValueError("Unknown composite mode")
