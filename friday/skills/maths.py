"""Quick, safe arithmetic without calling the LLM or using eval()."""

from __future__ import annotations

import ast
import math
import operator
import re

from friday.skills.base import SkillContext, SkillResult

_PREFIX_RE = re.compile(
    r"^(?:what(?:'s|s| is)|how much is|calculate|compute|solve|work out|math)\s+(?:the\s+)?(.+)$"
)
_BARE_START_RE = re.compile(r"^[-\d(]")
_BARE_OP_RE = re.compile(r"[+\-*/^%]|\b(?:plus|minus|times|divided|multiplied|squared|cubed|percent)\b")

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_MAX_ABS = 1e15


class _MathError(ValueError):
    """Invalid or unsafe expression."""


def _extract(lower: str) -> str | None:
    m = _PREFIX_RE.match(lower)
    if m:
        return m.group(1).strip()
    if _BARE_START_RE.match(lower) and _BARE_OP_RE.search(lower):
        return lower.strip()
    if re.match(r"^(?:square root of|sqrt of|root of)\b", lower):
        return lower.strip()
    return None


def _to_expression(expr: str) -> str | None:
    s = expr.strip()
    s = s.replace("×", "*").replace("÷", "/").replace("−", "-").replace("–", "-").replace("^", "**")
    s = re.sub(r"\bto the power of\b|\braised to(?: the power of)?\b", "**", s)
    s = re.sub(r"\bsquared\b", "**2", s)
    s = re.sub(r"\bcubed\b", "**3", s)
    s = re.sub(r"\bsquare root of\s+(\d+(?:\.\d+)?)", r"sqrt(\1)", s)
    s = re.sub(r"\b(?:multiplied by|multiply by|times)\b", "*", s)
    s = re.sub(r"\bdivided by\b|\bdivide by\b|\bover\b", "/", s)
    s = re.sub(r"\bplus\b", "+", s)
    s = re.sub(r"\bminus\b", "-", s)
    # "25 percent of 80" / "25% of 80" -> "((25/100)*80)"
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s+of\s+(\d+(?:\.\d+)?)", r"((\1/100)*\2)", s)
    # "x" between numbers means multiply: "12 x 7"
    s = re.sub(r"(?<=\d)\s*x\s*(?=\d)", "*", s)
    # Thousands separators: 1,000 -> 1000
    s = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", s)
    s = s.strip().rstrip("=").strip()
    if not s or not re.search(r"\d", s):
        return None
    probe = s.replace("sqrt", "S")
    if not re.fullmatch(r"[0-9+\-*/().\sS]+", probe) or "S" in probe and not re.search(r"S\s*\(", probe):
        return None
    if not re.search(r"[+\-*/]|S\s*\(", probe):
        return None
    return s


def _eval_node(node: ast.AST) -> float | int:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise _MathError("unsupported constant")
        return node.value
    if isinstance(node, ast.UnaryOp):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise _MathError("unsupported unary operator")
        return op(_eval_node(node.operand))
    if isinstance(node, ast.BinOp):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise _MathError("unsupported operator")
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > 1000:
                raise _MathError("exponent too large")
            if abs(left) > 1e6 and right > 10:
                raise _MathError("number too large")
        value = op(left, right)
        if isinstance(value, complex):
            raise _MathError("not a real number")
        if not math.isfinite(value) or abs(value) > _MAX_ABS:
            raise _MathError("result too large")
        return value
    if isinstance(node, ast.Call):
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "sqrt"
            and len(node.args) == 1
            and not node.keywords
        ):
            arg = _eval_node(node.args[0])
            if arg < 0:
                raise _MathError("not a real number")
            return math.sqrt(arg)
        raise _MathError("unsupported function")
    raise _MathError("unsupported expression")


def _format(value: float | int) -> str:
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise _MathError("not finite")
        if abs(value - round(value)) < 1e-9:
            return str(int(round(value)))
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return str(value)


def handle_maths(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    expr = _extract(lower)
    if expr is None:
        return None
    expression = _to_expression(expr)
    if expression is None:
        return None
    try:
        tree = ast.parse(expression, mode="eval")
        value = _eval_node(tree)
    except ZeroDivisionError:
        return SkillResult("math_error", "You can't divide by zero, boss.", {"expression": expression})
    except _MathError as exc:
        if "not a real number" in str(exc):
            return SkillResult("math_error", "That's not a real number, boss.", {"expression": expression})
        if "too large" in str(exc):
            return SkillResult("math_error", "That number's too big for me to chew on, boss.", {"expression": expression})
        return SkillResult(
            "math_error",
            "That doesn't compute, boss — check the expression.",
            {"expression": expression},
        )
    except (SyntaxError, ValueError, OverflowError):
        return SkillResult(
            "math_error",
            "That doesn't compute, boss — check the expression.",
            {"expression": expression},
        )
    try:
        formatted = _format(value)
    except _MathError:
        return SkillResult("math_error", "That number's too big for me to chew on, boss.")
    return SkillResult("math", f"That's {formatted}.", {"expression": expression, "result": formatted})
