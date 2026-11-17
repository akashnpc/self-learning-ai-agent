import pytest

from app.tools.calculator import evaluate
from app.tools.base import ToolError, ToolValidationError


@pytest.mark.parametrize(
    "expression, expected",
    [
        ("2 + 3 * 4", 14),
        ("(17 * 23 + 4) / 5", 79),
        ("0.1 + 0.2", 0.3),  # float noise is rounded away
        ("sqrt(144)", 12),
        ("2 ** 10", 1024),
        ("2 ^ 3", 8),  # ^ is treated as power, never XOR
        ("-3 + 5", 2),
        ("10 // 3", 3),
        ("10 % 4", 2),
        ("max(1, 2, 3) + min(4, 5)", 7),
        ("1,000 + 1", 1001),  # thousands separator
        ("factorial(5)", 120),
        ("round(3.14159, 2)", 3.14),
        ("15 / 100 * 240", 36),
    ],
)
def test_valid_expressions(expression, expected):
    assert evaluate(expression) == pytest.approx(expected)


def test_constants():
    assert evaluate("pi") == pytest.approx(3.14159265359)
    assert evaluate("2 * e") == pytest.approx(5.43656365692)


def test_division_by_zero_is_a_tool_error():
    with pytest.raises(ToolError, match="Division by zero"):
        evaluate("1 / 0")


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('echo hi')",
        "open('secret.txt')",
        "().__class__.__bases__",
        "[1, 2, 3]",
        "'a' * 5",
        "x + 1",
        "lambda: 1",
        "1 +",
        "eval('1+1')",
        "True + 1",
        "abs(x=1)",
    ],
)
def test_unsafe_or_invalid_expressions_are_rejected(expression):
    with pytest.raises(ToolValidationError):
        evaluate(expression)


@pytest.mark.parametrize("expression", ["10 ** 5000", "9 ** 9 ** 9", "factorial(1000)", "1e999", "sqrt(-1)"])
def test_resource_exhaustion_and_domain_errors(expression):
    with pytest.raises(ToolError):
        evaluate(expression)


def test_overly_complex_expression_rejected():
    with pytest.raises(ToolValidationError, match="too complex"):
        evaluate("+".join(["1"] * 80))
