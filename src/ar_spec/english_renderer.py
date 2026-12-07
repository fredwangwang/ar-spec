"""Deterministic template-based structured-English renderer (ARc PMC §3.1).

Translates QF_NIRA SMT-LIB expressions into unambiguous human-readable English
using fixed templates (zero LLM involvement, zero hallucination risk).
"""

from __future__ import annotations

from ar_spec.schema import SpecModel
from ar_spec.sexpr import SExpr, parse_sexpr

_INFIX_MAP = {
    "=": "equals",
    "<": "is less than",
    "<=": "is at most",
    ">": "is greater than",
    ">=": "is at least",
    "+": "+",
    "-": "-",
    "*": "*",
    "/": "/",
    "div": "div",
    "mod": "mod",
}


def render_expr_english(expr: str) -> str:
    """Deterministically render a QF_NIRA S-expression into structured English."""
    ast = parse_sexpr(expr)
    return _render_node(ast)


def _render_node(node: SExpr, *, top_level: bool = True) -> str:
    if isinstance(node, str):
        return node
    if not node:
        return "()"
    head = node[0]
    args = node[1:]

    if head == "not" and len(args) == 1:
        inner = args[0]
        if isinstance(inner, list) and inner and inner[0] == "=" and len(inner) == 3:
            return f"{_render_node(inner[1], top_level=False)} does not equal {_render_node(inner[2], top_level=False)}"
        return f"NOT ({_render_node(inner, top_level=False)})"

    if head == "and":
        parts = [_render_node(a, top_level=False) for a in args]
        joined = " AND ".join(parts)
        return joined if top_level else f"({joined})"

    if head == "or":
        parts = [_render_node(a, top_level=False) for a in args]
        joined = " OR ".join(parts)
        return joined if top_level else f"({joined})"

    if head == "=>" and len(args) == 2:
        lhs = _render_node(args[0], top_level=False)
        rhs = _render_node(args[1], top_level=False)
        res = f"IF {lhs}, THEN {rhs}"
        return res if top_level else f"({res})"

    if head == "ite" and len(args) == 3:
        cond = _render_node(args[0], top_level=False)
        t_br = _render_node(args[1], top_level=False)
        f_br = _render_node(args[2], top_level=False)
        return f"(IF {cond} THEN {t_br} ELSE {f_br})"

    if head == "distinct":
        parts = [_render_node(a, top_level=False) for a in args]
        return f"all of [{', '.join(parts)}] are distinct"

    if head == "xor" and len(args) == 2:
        return f"(EITHER {_render_node(args[0], top_level=False)} OR {_render_node(args[1], top_level=False)}, BUT NOT BOTH)"

    if head == "-" and len(args) == 1:
        return f"-{_render_node(args[0], top_level=False)}"

    if head in ("to_real", "to_int", "abs", "is_int") and len(args) == 1:
        return f"{head}({_render_node(args[0], top_level=False)})"

    if head in _INFIX_MAP and len(args) >= 2:
        op = _INFIX_MAP[head]
        parts = [_render_node(a, top_level=False) for a in args]
        joined = f" {op} ".join(parts)
        return joined if top_level else f"({joined})"

    if head == "let" and len(args) == 2 and isinstance(args[0], list):
        bindings = [
            f"{b[0]} = {_render_node(b[1], top_level=False)}"
            for b in args[0]
            if isinstance(b, list) and len(b) == 2
        ]
        return f"(LET {', '.join(bindings)} IN {_render_node(args[1], top_level=False)})"

    rendered_args = ", ".join(_render_node(a, top_level=False) for a in args)
    return f"{head}({rendered_args})"


def render_model_english(model: SpecModel) -> str:
    """Render the full SpecModel into deterministic structured English for human vetting."""
    lines: list[str] = [
        f"# Structured English View: {model.feature_name}",
        "",
        "_Deterministically rendered from `spec_model.json` using fixed templates (no LLM paraphrasing)._",
        "",
    ]

    if model.datatypes:
        lines.append("## Datatypes (Enumerated Domains)")
        for dt in model.datatypes:
            vals = ", ".join(f"`{v}`" for v in dt.values)
            desc = f" — {dt.description}" if dt.description else ""
            lines.append(f"- **{dt.name}** ∈ {{{vals}}}{desc}")
        lines.append("")

    if model.variables:
        lines.append("## Variables (Schema)")
        lines.append("| Variable | Type | Role | Meaning |")
        lines.append("|---|---|---|---|")
        for var in model.variables:
            desc = var.description or "_(no description)_"
            lines.append(f"| `{var.name}` | `{var.type}` | `{var.role}` | {desc} |")
        lines.append("")

    if model.background_axioms:
        lines.append("## Background Axioms (Always Hold)")
        for ax in model.background_axioms:
            eng = render_expr_english(ax.expr)
            note = f" _({ax.description})_" if ax.description else ""
            lines.append(f"- **{ax.id}** [`{ax.kind}`]: ALWAYS: {eng}.{note}")
        lines.append("")

    if model.rules:
        lines.append("## Rules / Acceptance Criteria")
        for rule in model.rules:
            ref = f" [Req {rule.requirement_ref}]" if rule.requirement_ref else ""
            if rule.is_ubiquitous:
                stmt = f"ALWAYS: {render_expr_english(rule.postcondition)}"
            else:
                stmt = f"IF {render_expr_english(rule.guard)}, THEN {render_expr_english(rule.postcondition)}"
            lines.append(f"- **{rule.id}**{ref} (`{rule.ears_pattern}`): {stmt}.")
            if rule.description:
                lines.append(f"  - _Author text_: {rule.description}")
        lines.append("")

    if model.completeness_scopes:
        lines.append("## Completeness Scopes")
        for cs in model.completeness_scopes:
            pre = render_expr_english(cs.precondition)
            rlist = ", ".join(f"`{r}`" for r in cs.rule_ids)
            lines.append(f"- **{cs.id}**: Whenever ({pre}), at least one of [{rlist}] MUST fire. _{cs.description}_")
        lines.append("")

    return "\n".join(lines)
