"""ARc PMC §3.1 symbolic test-case generator using Z3.

Generates provably-valid concrete scenarios covering:
1. Every rule firing positively under the full model
2. Every enum constructor of every input datatype
3. Numeric boundary probes around constants in inequalities (<, <=, >, >=, =)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import z3

from ar_spec.schema import SpecModel
from ar_spec.sexpr import SExpr, parse_sexpr
from ar_spec.smt_compiler import compile_model, extract_assignment


@dataclass
class SymbolicTestCase:
    id: str
    trigger_kind: str  # "rule_activation" | "enum_coverage" | "numeric_boundary"
    target: str
    inputs: dict[str, Any]
    derived: dict[str, Any]
    outputs: dict[str, Any]
    expected_verdict: str = "VALID"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "trigger_kind": self.trigger_kind,
            "target": self.target,
            "inputs": self.inputs,
            "derived": self.derived,
            "outputs": self.outputs,
            "expected_verdict": self.expected_verdict,
        }


def _parse_numeric_str(node: SExpr) -> str | None:
    if isinstance(node, str):
        return node
    if isinstance(node, list) and len(node) == 2 and node[0] == "-" and isinstance(node[1], str):
        return f"-{node[1]}"
    return None


def _real_boundary_delta(val_f: float) -> float:
    """Choose a domain-appropriate epsilon for Real boundaries (tighter for rates/fractions)."""
    if abs(val_f) <= 1.0 or val_f != int(val_f):
        return 0.01
    return 0.5


def _extract_numeric_probes(model: SpecModel) -> list[tuple[str, str]]:
    """Scan rules and axioms for comparisons (op var num) and build boundary probe exprs."""
    var_types = {v.name: v.type for v in model.variables}
    probes: list[tuple[str, str]] = []
    seen: set[str] = set()

    def walk(node: SExpr) -> None:
        if not isinstance(node, list) or not node:
            return
        head = node[0]
        if head in ("<", "<=", ">", ">=", "=") and len(node) == 3:
            lhs, rhs = node[1], node[2]
            pair: tuple[str, str] | None = None
            if isinstance(lhs, str) and lhs in var_types:
                num = _parse_numeric_str(rhs)
                if num is not None:
                    pair = (lhs, num)
            elif isinstance(rhs, str) and rhs in var_types:
                num = _parse_numeric_str(lhs)
                if num is not None:
                    pair = (rhs, num)
            if pair is not None:
                vname, num_str = pair
                vtype = var_types[vname]
                if vtype == "Int":
                    try:
                        val = int(num_str)
                    except ValueError:
                        val = None
                    if val is not None:
                        for delta, label in ((0, "eq"), (-1, "minus1"), (1, "plus1")):
                            cand = val + delta
                            lit = f"(- {abs(cand)})" if cand < 0 else str(cand)
                            expr = f"(= {vname} {lit})"
                            if expr not in seen:
                                seen.add(expr)
                                probes.append((f"{vname}=={cand} ({label})", expr))
                elif vtype == "Real":
                    try:
                        val_f = float(num_str)
                    except ValueError:
                        val_f = None
                    if val_f is not None:
                        step = _real_boundary_delta(val_f)
                        for delta, label in ((0.0, "eq"), (-step, "below"), (step, "above")):
                            cand = round(val_f + delta, 4)
                            lit = f"(- {abs(cand)})" if cand < 0 else str(cand)
                            expr = f"(= {vname} {lit})"
                            if expr not in seen:
                                seen.add(expr)
                                probes.append((f"{vname}=={cand} ({label})", expr))
        for child in node[1:]:
            walk(child)

    for ax in model.background_axioms:
        walk(parse_sexpr(ax.expr))
    for rule in model.rules:
        walk(parse_sexpr(rule.guard))
        walk(parse_sexpr(rule.postcondition))
    return probes


def _build_enum_probes(model: SpecModel) -> list[tuple[str, str]]:
    dt_map = model.datatype_map()
    probes: list[tuple[str, str]] = []
    for var in model.variables:
        if var.role in ("input", "event", "pre_state") and var.type in dt_map:
            for val in dt_map[var.type].values:
                probes.append((f"{var.name}=={val}", f"(= {var.name} {val})"))
    return probes


def generate_symbolic_tests(
    model: SpecModel,
    *,
    max_tests: int = 30,
    timeout_ms: int = 5000,
    include_negations: bool = False,
) -> list[SymbolicTestCase]:
    """Synthesize deduplicated, provably-valid test cases from SpecModel."""
    enum_probes = _build_enum_probes(model)
    num_probes = _extract_numeric_probes(model)

    extra_exprs: dict[str, str] = {}
    probe_meta: list[tuple[str, str, str]] = []  # (key, kind, target)

    for idx, (target, expr) in enumerate(enum_probes):
        key = f"__enum_{idx}"
        extra_exprs[key] = expr
        probe_meta.append((key, "enum_coverage", target))

    for idx, (target, expr) in enumerate(num_probes):
        key = f"__num_{idx}"
        extra_exprs[key] = expr
        probe_meta.append((key, "numeric_boundary", target))

    compiled = compile_model(model, extra_exprs=extra_exprs)

    base_solver = z3.Solver(ctx=compiled.ctx)
    base_solver.set("timeout", timeout_ms)
    for ax in compiled.axioms.values():
        base_solver.add(ax)
    for impl in compiled.implications.values():
        base_solver.add(impl)

    input_names = model.input_variable_names()
    derived_names = [v.name for v in model.variables if v.role == "derived"]
    output_names = model.output_variable_names()

    cases: list[SymbolicTestCase] = []
    seen_signatures: set[str] = set()

    def try_record(kind: str, target: str, extra_constraint: z3.BoolRef) -> None:
        if len(cases) >= max_tests:
            return
        base_solver.push()
        try:
            base_solver.add(extra_constraint)
            if base_solver.check() != z3.sat:
                return
            z3_m = base_solver.model()
            inputs = extract_assignment(z3_m, compiled.variables, only_names=input_names)
            derived = extract_assignment(z3_m, compiled.variables, only_names=derived_names)
            outputs = extract_assignment(z3_m, compiled.variables, only_names=output_names)
            sig = json.dumps({"i": inputs, "d": derived, "o": outputs}, sort_keys=True)
            if sig in seen_signatures:
                return
            seen_signatures.add(sig)
            cases.append(
                SymbolicTestCase(
                    id=f"TC{len(cases) + 1}",
                    trigger_kind=kind,
                    target=target,
                    inputs=inputs,
                    derived=derived,
                    outputs=outputs,
                )
            )
        finally:
            base_solver.pop()

    # 1. Cover every rule positively
    for rule in model.rules:
        g = compiled.guards[rule.id]
        p = compiled.postconditions[rule.id]
        try_record("rule_activation", rule.id, z3.And(g, p))

    # 1b. Optionally cover guard-negated scenarios for conditional rules (tests non-firing branches)
    if include_negations:
        for rule in model.rules:
            if rule.is_ubiquitous:
                continue
            g = compiled.guards[rule.id]
            try_record("rule_negation", f"not({rule.id})", z3.Not(g, ctx=compiled.ctx))

    # 2. Cover every enum constructor & numeric boundary probe
    for key, kind, target in probe_meta:
        if len(cases) >= max_tests:
            break
        try_record(kind, target, compiled.extras[key])

    return cases
