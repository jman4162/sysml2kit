"""Render sysmlpy's raw expression dicts back to source text.

sysmlpy nests every expression through one node per precedence level and keeps
no source positions. The renderer walks those levels in source order and raises
on any shape it does not know, because a guessed expression can state the
opposite of what the author wrote. Callers check the result against the source
with :func:`appears_in` before keeping it.
"""

from __future__ import annotations

import re
from typing import Any

#: Precedence level -> key holding its left operand (spellings are sysmlpy's).
_LEFT_OPERAND = {
    "NullCoalescingExpression": "implies",
    "ImpliesExpression": "or",
    "OrExpression": "xor",
    "XorExpression": "and",
    "AndExpression": "equality",
    "EqualityExpression": "classification",
    "ClassificationExpression": "relational",
    "RelationalExpression": "range",
    "RangeExpression": "additive",
    "AdditiveExpression": "multiplicitive",
    "MultiplicativeExpression": "exponential",
    "ExponentiationExpression": "unary",
}
_LITERALS = frozenset({"LiteralReal", "LiteralInteger", "LiteralString", "LiteralBoolean"})


class UnsupportedExpressionError(ValueError):
    """The expression uses a node shape the renderer does not know."""


def _operations(node: dict[str, Any]) -> list[tuple[str, Any]]:
    """Return (operator, right operand) pairs for one precedence level."""
    operation = node.get("operation")
    if operation:
        return [(item["operator"], item["operand"]) for item in operation]
    operators, operands = node.get("operator") or [], node.get("operand") or []
    if isinstance(operators, str):
        operators = [operators]
    if not isinstance(operands, list):
        operands = [operands]
    if len(operators) != len(operands):
        raise UnsupportedExpressionError(str(node.get("name")))
    return list(zip(operators, operands, strict=True))


def render(node: Any) -> str:
    """Return source text for an expression node, or raise."""
    name = node.get("name") if isinstance(node, dict) else None
    if name == "OwnedExpression":
        return render(node.get("expression"))
    if name == "ConditionalExpression" and not node.get("operator"):
        operands = node.get("operand") or []
        if len(operands) == 1:
            return render(operands[0])
    if name in _LEFT_OPERAND:
        parts = [render(node.get(_LEFT_OPERAND[name]))]
        for operator, operand in _operations(node):
            parts += [operator, render(operand)]
        return " ".join(parts)
    if name == "UnaryExpression" and not node.get("operand"):
        operator = node.get("operator") or ""
        return f"{operator}{' ' if operator.isalpha() else ''}{render(node.get('extent'))}"
    if name == "ExtentExpression" and not node.get("operator") and not node.get("operand"):
        return render(node.get("primary"))
    if name == "PrimaryExpression" and not node.get("ownedRelationship2"):
        return _render_primary(node)
    if name in ("BaseExpression", "EqualityExpressionReference"):
        return render(node.get("ownedRelationship"))
    if name == "EqualityExpressionMember":
        return render(node.get("ownedRelatedElement"))
    if name == "SequenceExpression" and not node.get("operation"):
        return f"({render(node.get('ownedRelationship'))})"
    if name in _LITERALS:
        return str(node.get("value"))
    if name == "FeatureReferenceExpression":
        return "::".join(_member_names(node.get("ownedRelationship")))
    raise UnsupportedExpressionError(str(name))


def _render_primary(node: dict[str, Any]) -> str:
    text = render(node.get("base"))
    chain = node.get("ownedRelationship1")
    if chain:
        text = ".".join([text, *_member_names(chain)])
    operations = _operations(node)
    for operator, operand in operations:
        inner = render(operand)
        if operator != "[" or not inner.startswith("("):
            raise UnsupportedExpressionError(f"PrimaryExpression {operator}")
        text = f"{text} [{inner[1:-1]}]"
    return text


def _member_names(members: Any) -> list[str]:
    if not isinstance(members, list) or len(members) != 1:
        raise UnsupportedExpressionError("feature member")
    element = members[0].get("memberElement") or {}
    if element.get("name") != "QualifiedName" or not element.get("names"):
        raise UnsupportedExpressionError("feature member")
    return [str(name) for name in element["names"]]


def squash(text: str) -> str:
    """Remove all whitespace, for comparing text whose spacing is not significant."""
    return re.sub(r"\s+", "", text)


def appears_in(expression: str, squashed_source: str) -> bool:
    """Whether ``expression`` is a complete constraint body in the source.

    Anchoring on the body's delimiters stops a truncated rendering, such as
    ``enabled`` for ``not enabled``, from matching.
    """
    pattern = r"(?:\{|;|\*/)" + re.escape(squash(expression)) + r";?\}"
    return re.search(pattern, squashed_source) is not None


def literal_operand(node: Any) -> dict[str, Any] | None:
    """Return the unary node of an expression that is one signed literal or name.

    None means the expression computes something, so no single literal inside it
    is its value.
    """
    while isinstance(node, dict):
        name = node.get("name")
        if name == "UnaryExpression":
            base = ((node.get("extent") or {}).get("primary") or {}).get("base") or {}
            inner = base.get("ownedRelationship") or {}
            if inner.get("name") == "SequenceExpression" and not node.get("operator"):
                if inner.get("operation"):
                    return None
                node = inner.get("ownedRelationship")
                continue
            return node
        if name == "OwnedExpression":
            node = node.get("expression")
        elif name == "ConditionalExpression":
            operands = node.get("operand") or []
            if node.get("operator") or len(operands) != 1:
                return None
            node = operands[0]
        elif name in _LEFT_OPERAND:
            if node.get("operation") or node.get("operator") or node.get("operand"):
                return None
            node = node.get(_LEFT_OPERAND[name])
        else:
            return None
    return None
