"""Calculator tool: evaluates arithmetic by walking a whitelisted AST (never eval())."""

import ast
import math
import operator
import re
from typing import Any

from pydantic import Field

from app.tools.base import StrictArgs, Tool, ToolContext, ToolError, ToolResult, ToolValidationError

MAX_EXPRESSION_CHARS = 200
MAX_NODES = 100
MAX_POW_BITS = 4096
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")


class CalculatorArgs(StrictArgs):
    expression: str = Field(
        min_length=1,
        max_length=MAX_EXPRESSION_CHARS,
        description=(
            "Arithmetic expression, e.g. '(17 * 23 + 4) / 5' or 'sqrt(144) + 2 ** 3'. "
            "Operators: + - * / // % **. Functions: sqrt, abs, round, floor, ceil, exp, log, log10, "
            "log2, sin, cos, tan, factorial, min, max. Constants: pi, e. "
            "Percentages must be written as multiplication (15% of 240 -> 0.15 * 240)."
        ),
    )


def _pow(base: Any, exp: Any) -> Any:
    if isinstance(base, int) and isinstance(exp, int) and exp > 0 and abs(base) > 1:
        if exp * math.log2(abs(base)) > MAX_POW_BITS:
            raise ToolError("Result of the power operation is too large")
    elif abs(exp) > 10_000:
        raise ToolError("Exponent is too large")
    return operator.pow(base, exp)


def _factorial(n: Any) -> int:
    if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 500:
        raise ToolError("factorial requires an integer between 0 and 500")
    return math.factorial(n)


_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: _pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCTIONS = {
    "sqrt": math.sqrt, "abs": abs, "round": round, "floor": math.floor, "ceil": math.ceil,
    "exp": math.exp, "log": math.log, "log10": math.log10, "log2": math.log2,
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "factorial": _factorial,
    "min": min, "max": max,
}
_CONSTANTS = {"pi": math.pi, "e": math.e}


def _eval(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ToolValidationError("Only numbers are allowed in expressions")
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        return _BINARY[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Name):
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        raise ToolValidationError(f"Unknown name '{node.id}'. Allowed constants: pi, e")
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS or node.keywords:
            raise ToolValidationError(f"Function not allowed. Allowed: {', '.join(_FUNCTIONS)}")
        return _FUNCTIONS[node.func.id](*[_eval(a) for a in node.args])
    raise ToolValidationError("Unsupported syntax in expression")


def evaluate(expression: str) -> int | float:
    cleaned = expression.replace("^", "**").replace("×", "*").replace("÷", "/")
    cleaned = _THOUSANDS.sub("", cleaned)  # '1,000' -> '1000' but leave 'max(1, 2)' alone
    try:
        tree = ast.parse(cleaned, mode="eval")
    except (SyntaxError, ValueError):
        raise ToolValidationError("Could not parse the expression; use plain arithmetic") from None
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise ToolValidationError("Expression is too complex")
    try:
        value = _eval(tree)
    except ZeroDivisionError:
        raise ToolError("Division by zero") from None
    except (ValueError, OverflowError, TypeError) as exc:
        raise ToolError(f"Math error: {exc}") from None
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ToolError("Result is not a finite number")
        value = round(value, 12)
        if value.is_integer() and abs(value) < 1e15:
            value = int(value)
    return value


def _run(args: CalculatorArgs, ctx: ToolContext) -> ToolResult:
    value = evaluate(args.expression)
    return ToolResult(
        data={"expression": args.expression, "result": value},
        summary=f"{args.expression} = {value}",
    )


calculator_tool = Tool(
    name="calculator",
    description="Evaluate a mathematical expression exactly. Use for any arithmetic instead of computing it yourself.",
    args_model=CalculatorArgs,
    handler=_run,
)
