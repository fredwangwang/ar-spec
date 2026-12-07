"""Deterministic SMT-LIB2 rendering and single-batch Z3 compilation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import z3

from ar_spec.schema import SpecModel


@dataclass(frozen=True)
class CompilationError:
    location: str
    item_id: str
    field: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "location": self.location,
            "item_id": self.item_id,
            "field": self.field,
            "message": self.message,
        }


class ModelCompilationException(RuntimeError):
    """Raised when one or more expressions in SpecModel fail Z3 compilation."""

    def __init__(self, errors: list[CompilationError]) -> None:
        self.errors = errors
        msg = "; ".join(f"{e.location}:{e.item_id}.{e.field}: {e.message}" for e in errors)
        super().__init__(msg)


@dataclass
class CompiledModel:
    model: SpecModel
    ctx: z3.Context
    variables: dict[str, z3.ExprRef]
    axioms: dict[str, z3.BoolRef]
    guards: dict[str, z3.BoolRef]
    postconditions: dict[str, z3.BoolRef]
    implications: dict[str, z3.BoolRef]
    scope_preconditions: dict[str, z3.BoolRef]
    extras: dict[str, z3.BoolRef]


def render_declarations(model: SpecModel) -> str:
    lines: list[str] = []
    for dt in model.datatypes:
        ctors = " ".join(f"({val})" for val in dt.values)
        if dt.description:
            lines.append(f"; Datatype {dt.name}: {dt.description}")
        lines.append(f"(declare-datatype {dt.name} ({ctors}))")
    if model.datatypes:
        lines.append("")
    for var in model.variables:
        if var.description:
            lines.append(f"; [{var.role}] {var.name}: {var.description}")
        lines.append(f"(declare-const {var.name} {var.type})")
    return "\n".join(lines)


def render_smt2(
    model: SpecModel,
    *,
    include_check_sat: bool = True,
    include_unsat_core_option: bool = True,
) -> str:
    """Compile SpecModel into a standalone QF_NIRA SMT-LIB2 document."""
    parts: list[str] = [
        f"; Formal Specification Model: {model.feature_name}",
        "; Fragment: QF_NIRA (Quantifier-Free Nonlinear Integer/Real Arithmetic + Enum Datatypes)",
    ]
    if model.source_spec:
        parts.append(f"; Source Spec: {model.source_spec}")
    if include_unsat_core_option:
        parts.append("(set-option :produce-unsat-cores true)")
    parts.append("")
    parts.append(render_declarations(model))

    if model.background_axioms:
        parts.append("\n; === Background Axioms ===")
        for ax in model.background_axioms:
            if ax.description:
                parts.append(f"; {ax.id} ({ax.kind}): {ax.description}")
            parts.append(f"(assert (! {ax.expr} :named {ax.id}))")

    if model.rules:
        parts.append("\n; === Rules / Acceptance Criteria ===")
        for rule in model.rules:
            ref = f" [Req {rule.requirement_ref}]" if rule.requirement_ref else ""
            if rule.description:
                parts.append(f"; {rule.id}{ref} ({rule.ears_pattern}): {rule.description}")
            parts.append(f"(assert (! {rule.implication_expr()} :named {rule.id}))")

    if include_check_sat:
        parts.append("\n(check-sat)")
    return "\n".join(parts) + "\n"


def _build_batch_smt2(
    model: SpecModel,
    extra_exprs: dict[str, str],
) -> tuple[str, list[tuple[str, str, str]]]:
    """Build a single SMT-LIB2 script whose assertions map 1:1 to named handles."""
    lines = [render_declarations(model)]
    index_map: list[tuple[str, str, str]] = []

    for var in model.variables:
        lines.append(f"(assert (= {var.name} {var.name}))")
        index_map.append(("var", var.name, "decl"))

    for ax in model.background_axioms:
        lines.append(f"(assert {ax.expr})")
        index_map.append(("axiom", ax.id, "expr"))

    for rule in model.rules:
        lines.append(f"(assert {rule.guard})")
        index_map.append(("guard", rule.id, "guard"))
        lines.append(f"(assert {rule.postcondition})")
        index_map.append(("post", rule.id, "postcondition"))
        lines.append(f"(assert {rule.implication_expr()})")
        index_map.append(("impl", rule.id, "implication"))

    for cs in model.completeness_scopes:
        lines.append(f"(assert {cs.precondition})")
        index_map.append(("scope", cs.id, "precondition"))

    for key, expr in extra_exprs.items():
        lines.append(f"(assert {expr})")
        index_map.append(("extra", key, "expr"))

    return "\n".join(lines), index_map


def _diagnose_errors(
    model: SpecModel,
    extra_exprs: dict[str, str],
) -> list[CompilationError]:
    """Pinpoint the exact item(s) causing Z3 parse/type errors for self-repair."""
    errors: list[CompilationError] = []
    decls = render_declarations(model)

    # First verify declarations alone parse cleanly.
    decl_ctx = z3.Context(smtlib2_compliant=True)
    try:
        z3.parse_smt2_string(decls + "\n(assert true)", ctx=decl_ctx)
    except z3.Z3Exception as exc:
        errors.append(
            CompilationError(
                location="declarations",
                item_id="schema",
                field="datatypes/variables",
                message=str(exc).strip(),
            )
        )
        return errors

    probes: list[tuple[str, str, str, str]] = []
    for ax in model.background_axioms:
        probes.append(("background_axioms", ax.id, "expr", ax.expr))
    for rule in model.rules:
        probes.append(("rules", rule.id, "guard", rule.guard))
        probes.append(("rules", rule.id, "postcondition", rule.postcondition))
    for cs in model.completeness_scopes:
        probes.append(("completeness_scopes", cs.id, "precondition", cs.precondition))
    for key, expr in extra_exprs.items():
        probes.append(("extra", key, "expr", expr))

    for loc, item_id, field, expr in probes:
        probe_ctx = z3.Context(smtlib2_compliant=True)
        try:
            z3.parse_smt2_string(f"{decls}\n(assert {expr})", ctx=probe_ctx)
        except z3.Z3Exception as exc:
            errors.append(
                CompilationError(
                    location=loc,
                    item_id=item_id,
                    field=field,
                    message=str(exc).strip(),
                )
            )
    return errors


def compile_model(
    model: SpecModel,
    *,
    extra_exprs: dict[str, str] | None = None,
) -> CompiledModel:
    """Compile SpecModel (and optional extra Bool expressions) in one isolated Z3 Context."""
    extras_in = extra_exprs or {}
    script, index_map = _build_batch_smt2(model, extras_in)
    ctx = z3.Context(smtlib2_compliant=True)
    try:
        ast_vec = z3.parse_smt2_string(script, ctx=ctx)
    except z3.Z3Exception as exc:
        diagnosed = _diagnose_errors(model, extras_in)
        if not diagnosed:
            diagnosed = [
                CompilationError("model", model.feature_name, "smt2", str(exc).strip())
            ]
        raise ModelCompilationException(diagnosed) from exc

    variables: dict[str, z3.ExprRef] = {}
    axioms: dict[str, z3.BoolRef] = {}
    guards: dict[str, z3.BoolRef] = {}
    postconditions: dict[str, z3.BoolRef] = {}
    implications: dict[str, z3.BoolRef] = {}
    scope_preconditions: dict[str, z3.BoolRef] = {}
    extras: dict[str, z3.BoolRef] = {}

    for i, (kind, key, _) in enumerate(index_map):
        expr = ast_vec[i]
        if kind == "var":
            variables[key] = expr.arg(0)
        elif kind == "axiom":
            axioms[key] = expr
        elif kind == "guard":
            guards[key] = expr
        elif kind == "post":
            postconditions[key] = expr
        elif kind == "impl":
            implications[key] = expr
        elif kind == "scope":
            scope_preconditions[key] = expr
        elif kind == "extra":
            extras[key] = expr

    return CompiledModel(
        model=model,
        ctx=ctx,
        variables=variables,
        axioms=axioms,
        guards=guards,
        postconditions=postconditions,
        implications=implications,
        scope_preconditions=scope_preconditions,
        extras=extras,
    )


def format_z3_value(val: z3.ExprRef) -> Any:
    """Convert a Z3 model value into a clean JSON-serializable Python value."""
    if z3.is_true(val):
        return True
    if z3.is_false(val):
        return False
    if z3.is_int_value(val):
        return val.as_long()
    if z3.is_rational_value(val):
        num = val.numerator_as_long()
        den = val.denominator_as_long()
        if den == 1:
            return float(num)
        return round(num / den, 6)
    if z3.is_algebraic_value(val):
        return val.approx(6).as_decimal(6).rstrip("?")
    return str(val)


def extract_assignment(
    z3_model: z3.ModelRef,
    variables: dict[str, z3.ExprRef],
    *,
    only_names: list[str] | None = None,
) -> dict[str, Any]:
    names = only_names if only_names is not None else list(variables.keys())
    out: dict[str, Any] = {}
    for name in names:
        if name not in variables:
            continue
        evaluated = z3_model.eval(variables[name], model_completion=True)
        out[name] = format_z3_value(evaluated)
    return out
