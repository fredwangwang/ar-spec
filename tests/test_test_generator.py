"""Tests for ARc PMC §3.1 symbolic test-case generator."""

from __future__ import annotations

from pathlib import Path

import z3

from ar_spec.schema import load_spec_model
from ar_spec.smt_compiler import compile_model
from ar_spec.test_generator import generate_symbolic_tests

ROOT = Path(__file__).resolve().parents[1]


def test_symbolic_test_generator_covers_rules_and_enums_and_is_sound() -> None:
    model = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")
    cases = generate_symbolic_tests(model, max_tests=25)
    assert len(cases) >= 5

    kinds = {c.trigger_kind for c in cases}
    assert "rule_activation" in kinds
    assert "enum_coverage" in kinds

    # Verify every generated scenario genuinely satisfies the Z3 policy model
    compiled = compile_model(model)
    for tc in cases:
        s = z3.Solver(ctx=compiled.ctx)
        for ax in compiled.axioms.values():
            s.add(ax)
        for impl in compiled.implications.values():
            s.add(impl)
        all_vals = {**tc.inputs, **tc.derived, **tc.outputs}
        for name, val in all_vals.items():
            var = compiled.variables[name]
            if isinstance(val, bool):
                s.add(var == z3.BoolVal(val, ctx=compiled.ctx))
            elif isinstance(val, int):
                s.add(var == z3.IntVal(val, ctx=compiled.ctx))
            elif isinstance(val, float):
                # Allow small rounding tolerance from 6-decimal formatting
                eps = z3.RealVal("0.0001", ctx=compiled.ctx)
                rval = z3.RealVal(str(val), ctx=compiled.ctx)
                s.add(var >= rval - eps, var <= rval + eps)
        assert s.check() == z3.sat, f"Generated test case {tc.id} failed Z3 soundness check"
