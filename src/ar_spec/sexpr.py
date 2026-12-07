"""Lightweight SMT-LIB2 S-expression parser, QF_NIRA checker, and AST helpers."""

from __future__ import annotations

import re
from typing import Union

SExpr = Union[str, list["SExpr"]]

QF_NIRA_OPERATORS = frozenset(
    {
        "+",
        "-",
        "*",
        "/",
        "div",
        "mod",
        "abs",
        "to_real",
        "to_int",
        "is_int",
        "=",
        "distinct",
        "<",
        "<=",
        ">",
        ">=",
        "and",
        "or",
        "not",
        "=>",
        "xor",
        "ite",
        "let",
    }
)

FORBIDDEN_OPERATORS = frozenset(
    {
        "forall",
        "exists",
        "lambda",
        "select",
        "store",
        "match",
        "as",
        "!",
    }
)

BOOL_LITERALS = frozenset({"true", "false"})
_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


class SExprError(ValueError):
    """Raised when an SMT-LIB2 expression cannot be parsed."""


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch == ";":
            while i < n and text[i] != "\n":
                i += 1
        elif ch in "()":
            tokens.append(ch)
            i += 1
        elif ch == "|":
            j = i + 1
            while j < n and text[j] != "|":
                j += 1
            if j >= n:
                raise SExprError("Unterminated quoted symbol '|...|'")
            tokens.append(text[i : j + 1])
            i = j + 1
        elif ch == '"':
            j = i + 1
            while j < n:
                if text[j] == '"' and (j + 1 >= n or text[j + 1] != '"'):
                    break
                if text[j] == '"' and j + 1 < n and text[j + 1] == '"':
                    j += 2
                    continue
                j += 1
            if j >= n:
                raise SExprError("Unterminated string literal")
            tokens.append(text[i : j + 1])
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in "();":
                j += 1
            tokens.append(text[i:j])
            i = j
    return tokens


def parse_sexpr(text: str) -> SExpr:
    tokens = tokenize(text)
    if not tokens:
        raise SExprError("Empty SMT-LIB expression")

    def parse_at(idx: int) -> tuple[SExpr, int]:
        tok = tokens[idx]
        if tok == "(":
            items: list[SExpr] = []
            idx += 1
            while idx < len(tokens) and tokens[idx] != ")":
                item, idx = parse_at(idx)
                items.append(item)
            if idx >= len(tokens):
                raise SExprError("Unclosed '(' in SMT-LIB expression")
            return items, idx + 1
        if tok == ")":
            raise SExprError("Unexpected ')' in SMT-LIB expression")
        return tok, idx + 1

    ast, next_idx = parse_at(0)
    if next_idx != len(tokens):
        raise SExprError(
            f"Trailing tokens after expression: {' '.join(tokens[next_idx:])}"
        )
    return ast


def format_sexpr(ast: SExpr) -> str:
    if isinstance(ast, str):
        return ast
    return "(" + " ".join(format_sexpr(child) for child in ast) + ")"


def normalize_sexpr(text: str) -> str:
    return format_sexpr(parse_sexpr(text))


def is_literal(tok: str) -> bool:
    if tok in BOOL_LITERALS:
        return True
    if _NUM_RE.match(tok):
        return True
    if tok.startswith('"') and tok.endswith('"'):
        return True
    return False


def check_qf_nira_fragment(text: str) -> list[str]:
    """Return list of QF_NIRA fragment violation messages (empty if compliant)."""
    try:
        ast = parse_sexpr(text)
    except SExprError as exc:
        return [f"Syntax error: {exc}"]

    violations: list[str] = []

    def walk(node: SExpr) -> None:
        if isinstance(node, str):
            if node.startswith('"'):
                violations.append(
                    f"String literal {node} is outside QF_NIRA (use enum Datatype instead)"
                )
            return
        if not node:
            violations.append("Empty S-expression '()'")
            return
        head = node[0]
        if not isinstance(head, str):
            violations.append(
                f"Non-symbol operator head '{format_sexpr(head)}' is not allowed in QF_NIRA"
            )
            for child in node:
                walk(child)
            return
        if head in FORBIDDEN_OPERATORS:
            violations.append(
                f"Operator '{head}' is forbidden in quantifier-free QF_NIRA fragment"
            )
            return
        if head.startswith(("bv", "str.", "seq.", "re.")):
            violations.append(
                f"Theory operator '{head}' is outside QF_NIRA (Int/Real/Bool/Datatypes only)"
            )
            return
        if head not in QF_NIRA_OPERATORS:
            violations.append(
                f"Unsupported operator or uninterpreted function application '{head}' in QF_NIRA"
            )
        if head == "let":
            if len(node) != 3 or not isinstance(node[1], list):
                violations.append("Malformed 'let' expression; expected (let ((x e) ...) body)")
                return
            for binding in node[1]:
                if not isinstance(binding, list) or len(binding) != 2 or not isinstance(binding[0], str):
                    violations.append("Malformed binding in 'let'")
                else:
                    walk(binding[1])
            walk(node[2])
            return
        for child in node[1:]:
            walk(child)

    walk(ast)
    return violations


def extract_free_symbols(text: str) -> set[str]:
    """Return all free symbol identifiers referenced in an SMT-LIB expression."""
    ast = parse_sexpr(text)
    symbols: set[str] = set()

    def walk(node: SExpr, bound: frozenset[str]) -> None:
        if isinstance(node, str):
            if not is_literal(node) and node not in bound:
                symbols.add(node)
            return
        if not node:
            return
        head = node[0]
        if head == "let" and len(node) == 3 and isinstance(node[1], list):
            new_bound = set(bound)
            for binding in node[1]:
                if isinstance(binding, list) and len(binding) == 2 and isinstance(binding[0], str):
                    walk(binding[1], bound)
                    new_bound.add(binding[0])
            walk(node[2], frozenset(new_bound))
            return
        for child in node[1:]:
            walk(child, bound)

    walk(ast, frozenset())
    return symbols


def rename_symbols(text: str, mapping: dict[str, str]) -> str:
    """AST-safe symbol renaming respecting lexical 'let' bindings."""
    if not mapping:
        return text
    ast = parse_sexpr(text)

    def rewrite(node: SExpr, bound: frozenset[str]) -> SExpr:
        if isinstance(node, str):
            if node not in bound and node in mapping:
                return mapping[node]
            return node
        if not node:
            return node
        head = node[0]
        if head == "let" and len(node) == 3 and isinstance(node[1], list):
            new_bindings: list[SExpr] = []
            new_bound = set(bound)
            for binding in node[1]:
                if isinstance(binding, list) and len(binding) == 2 and isinstance(binding[0], str):
                    new_bindings.append([binding[0], rewrite(binding[1], bound)])
                    new_bound.add(binding[0])
                else:
                    new_bindings.append(rewrite(binding, bound))
            return ["let", new_bindings, rewrite(node[2], frozenset(new_bound))]
        return [head] + [rewrite(child, bound) for child in node[1:]]

    return format_sexpr(rewrite(ast, frozenset()))
