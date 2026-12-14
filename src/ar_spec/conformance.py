"""Spec-to-code conformance testing: pytest scaffold generation & Z3 oracle verification.

Bridges the last mile between a vetted formal specification (`spec_model.json`)
and real implementation code in any language:
1. Synthesizes rich Z3 conformance vectors (rule activations, guard negations,
   enum coverage, and adaptive numeric boundaries) and optionally scaffolds a
   parametrized pytest suite.
2. Evaluates actual execution traces `(inputs, actual_outputs)` from real code
   against the Z3 policy model `M` as a formal oracle, pinpointing exact violated
   spec rules via unsat cores and providing concrete valid expected outputs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import z3

from ar_spec.schema import SpecModel, VariableDef
from ar_spec.smt_compiler import CompiledModel, compile_model, extract_assignment
from ar_spec.test_generator import SymbolicTestCase


@dataclass
class ConformanceCaseResult:
    id: str
    status: str  # "PASS" | "FAIL" | "INVALID_INPUT" | "UNKNOWN"
    inputs: dict[str, Any]
    actual_outputs: dict[str, Any]
    violated_rules: list[dict[str, str]] = field(default_factory=list)
    expected_valid_outputs: dict[str, Any] | None = None
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "status": self.status,
            "inputs": self.inputs,
            "actual_outputs": self.actual_outputs,
        }
        if self.violated_rules:
            out["violated_rules"] = self.violated_rules
        if self.expected_valid_outputs is not None:
            out["expected_valid_outputs"] = self.expected_valid_outputs
        if self.message:
            out["message"] = self.message
        return out


@dataclass
class ConformanceReport:
    feature_name: str
    total_cases: int
    passed_count: int
    failed_count: int
    invalid_input_count: int
    unknown_count: int
    results: list[ConformanceCaseResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (
            self.total_cases > 0
            and self.failed_count == 0
            and self.invalid_input_count == 0
            and self.unknown_count == 0
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "feature_name": self.feature_name,
            "passed": self.passed,
            "summary": {
                "total_cases": self.total_cases,
                "passed": self.passed_count,
                "failed": self.failed_count,
                "invalid_input": self.invalid_input_count,
                "unknown": self.unknown_count,
            },
            "results": [r.to_dict() for r in self.results],
        }


def _describe_core(model: SpecModel, core_ids: list[str]) -> list[dict[str, str]]:
    ax_map = {a.id: a for a in model.background_axioms}
    rule_map = model.rule_map()
    out: list[dict[str, str]] = []
    for cid in core_ids:
        if cid in rule_map:
            r = rule_map[cid]
            out.append(
                {
                    "id": r.id,
                    "kind": "rule",
                    "requirement_ref": r.requirement_ref,
                    "description": r.description,
                    "expr": r.implication_expr(),
                }
            )
        elif cid in ax_map:
            a = ax_map[cid]
            out.append(
                {
                    "id": a.id,
                    "kind": "axiom",
                    "description": a.description,
                    "expr": a.expr,
                }
            )
    return out


def _value_constraint(
    var_def: VariableDef,
    var_ref: z3.ExprRef,
    val: Any,
    compiled: CompiledModel,
    *,
    float_tolerance: float,
) -> z3.BoolRef:
    ctx = compiled.ctx
    vtype = var_def.type
    dt_map = compiled.model.datatype_map()

    if vtype == "Bool":
        if not isinstance(val, bool):
            raise ValueError(f"Variable '{var_def.name}' expects Bool, got {type(val).__name__}: {val!r}")
        return var_ref == z3.BoolVal(val, ctx=ctx)

    if vtype == "Int":
        if isinstance(val, bool) or not isinstance(val, int):
            raise ValueError(f"Variable '{var_def.name}' expects Int, got {type(val).__name__}: {val!r}")
        return var_ref == z3.IntVal(val, ctx=ctx)

    if vtype == "Real":
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise ValueError(f"Variable '{var_def.name}' expects Real, got {type(val).__name__}: {val!r}")
        rval = z3.RealVal(str(val), ctx=ctx)
        if float_tolerance > 0:
            eps = z3.RealVal(str(float_tolerance), ctx=ctx)
            return z3.And(var_ref >= rval - eps, var_ref <= rval + eps)
        return var_ref == rval

    if vtype in dt_map:
        if not isinstance(val, str) or val not in dt_map[vtype].values:
            raise ValueError(
                f"Variable '{var_def.name}' expects {vtype} in {dt_map[vtype].values}, got {val!r}"
            )
        sort = var_ref.sort()
        for idx in range(sort.num_constructors()):
            ctor = sort.constructor(idx)
            if ctor.name() == val:
                return var_ref == ctor()
        raise ValueError(f"Enum constructor '{val}' not found on Z3 sort '{vtype}'")

    raise ValueError(f"Unsupported variable type '{vtype}' for '{var_def.name}'")


def load_observations(path: str | Path) -> list[dict[str, Any]]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        if "results" in raw:
            items = raw["results"]
        elif "test_cases" in raw:
            items = raw["test_cases"]
        elif "observations" in raw:
            items = raw["observations"]
        else:
            raise ValueError(
                f"Expected JSON list or object with 'results'/'observations'/'test_cases' key in {path}"
            )
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValueError(f"Expected JSON list or object in {path}")
    if not isinstance(items, list):
        raise ValueError(f"Observations payload in {path} must be a list")
    return items


def check_execution_results(
    model: SpecModel,
    observations: list[dict[str, Any]],
    *,
    float_tolerance: float = 1e-4,
    timeout_ms: int = 5000,
) -> ConformanceReport:
    """Verify real implementation `(inputs, outputs)` observations against SpecModel via Z3."""
    compiled = compile_model(model)
    var_map = model.variable_map()
    output_names = model.output_variable_names()
    derived_and_out = model.derived_and_output_names()

    def _new_policy_solver() -> z3.Solver:
        s = z3.Solver(ctx=compiled.ctx)
        s.set("timeout", timeout_ms)
        s.set("unsat_core", True)
        for ax_id, ax_expr in compiled.axioms.items():
            s.assert_and_track(ax_expr, ax_id)
        for r_id, r_expr in compiled.implications.items():
            s.assert_and_track(r_expr, r_id)
        return s

    results: list[ConformanceCaseResult] = []
    passed_count = 0
    failed_count = 0
    invalid_input_count = 0
    unknown_count = 0

    for idx, obs in enumerate(observations, start=1):
        cid = str(obs.get("id", f"OBS{idx}"))
        inputs = dict(obs.get("inputs", {}))
        # Accept either `actual_outputs` or `outputs` (plus optional `derived`)
        actual_outputs = dict(obs.get("actual_outputs", obs.get("outputs", {})))
        if "derived" in obs and isinstance(obs["derived"], dict):
            # Only merge derived values if explicitly provided and not colliding with outputs
            for k, v in obs["derived"].items():
                actual_outputs.setdefault(k, v)

        # Validate unknown symbols upfront
        unknown_syms = [k for k in (*inputs.keys(), *actual_outputs.keys()) if k not in var_map]
        if unknown_syms:
            raise ValueError(
                f"Observation '{cid}' references undeclared model variable(s): {', '.join(unknown_syms)}"
            )

        # 1. Check whether the input scenario itself is reachable under M
        s_in = _new_policy_solver()
        for k, v in inputs.items():
            constr = _value_constraint(
                var_map[k],
                compiled.variables[k],
                v,
                compiled,
                float_tolerance=float_tolerance,
            )
            s_in.assert_and_track(constr, f"__in:{k}")

        res_in = s_in.check()
        if res_in == z3.unknown:
            unknown_count += 1
            results.append(
                ConformanceCaseResult(
                    id=cid,
                    status="UNKNOWN",
                    inputs=inputs,
                    actual_outputs=actual_outputs,
                    message="Z3 timed out checking input reachability.",
                )
            )
            continue
        if res_in == z3.unsat:
            invalid_input_count += 1
            core = sorted(str(x) for x in s_in.unsat_core() if not str(x).startswith("__"))
            results.append(
                ConformanceCaseResult(
                    id=cid,
                    status="INVALID_INPUT",
                    inputs=inputs,
                    actual_outputs=actual_outputs,
                    violated_rules=_describe_core(model, core),
                    message="Input assignment violates model background axioms or preconditions.",
                )
            )
            continue

        valid_model_for_input = s_in.model()
        expected_cols = [k for k in actual_outputs.keys() if k in compiled.variables] or output_names or derived_and_out
        expected_example = extract_assignment(
            valid_model_for_input, compiled.variables, only_names=expected_cols
        )

        # 2. Check whether M ∧ inputs ∧ actual_outputs is satisfiable
        s_out = _new_policy_solver()
        for k, v in inputs.items():
            constr = _value_constraint(
                var_map[k],
                compiled.variables[k],
                v,
                compiled,
                float_tolerance=float_tolerance,
            )
            s_out.assert_and_track(constr, f"__in:{k}")
        for k, v in actual_outputs.items():
            constr = _value_constraint(
                var_map[k],
                compiled.variables[k],
                v,
                compiled,
                float_tolerance=float_tolerance,
            )
            s_out.assert_and_track(constr, f"__out:{k}")

        res_out = s_out.check()
        if res_out == z3.sat:
            passed_count += 1
            results.append(
                ConformanceCaseResult(
                    id=cid,
                    status="PASS",
                    inputs=inputs,
                    actual_outputs=actual_outputs,
                )
            )
        elif res_out == z3.unsat:
            failed_count += 1
            core = sorted(str(x) for x in s_out.unsat_core() if not str(x).startswith("__"))
            results.append(
                ConformanceCaseResult(
                    id=cid,
                    status="FAIL",
                    inputs=inputs,
                    actual_outputs=actual_outputs,
                    violated_rules=_describe_core(model, core),
                    expected_valid_outputs=expected_example,
                    message="Actual implementation output contradicts the formal specification model.",
                )
            )
        else:
            unknown_count += 1
            results.append(
                ConformanceCaseResult(
                    id=cid,
                    status="UNKNOWN",
                    inputs=inputs,
                    actual_outputs=actual_outputs,
                    message="Z3 timed out checking output conformance.",
                )
            )

    return ConformanceReport(
        feature_name=model.feature_name,
        total_cases=len(observations),
        passed_count=passed_count,
        failed_count=failed_count,
        invalid_input_count=invalid_input_count,
        unknown_count=unknown_count,
        results=results,
    )


def render_conformance_markdown(model: SpecModel, report: ConformanceReport) -> str:
    """Render a plain-language Markdown report of code conformance against SpecModel."""
    badge = "PASSED" if report.passed else "FAILED"
    lines: list[str] = [
        f"# Code Conformance Report: {model.feature_name}",
        "",
        f"**Overall Verdict:** `{badge}`",
        "",
        "## Summary",
        f"- Total cases checked: **{report.total_cases}**",
        f"- Passed: **{report.passed_count}**",
        f"- Failed (spec violations): **{report.failed_count}**",
        f"- Invalid inputs: **{report.invalid_input_count}**",
        f"- Unknown (timeout): **{report.unknown_count}**",
        "",
    ]
    failures = [r for r in report.results if r.status != "PASS"]
    if not failures:
        lines.append("All observed implementation outputs conform to the verified formal specification.")
    else:
        lines.append("## Non-Conformant Cases")
        for r in failures:
            inp_str = ", ".join(f"`{k}={v}`" for k, v in r.inputs.items())
            out_str = ", ".join(f"`{k}={v}`" for k, v in r.actual_outputs.items())
            lines.append(f"- **`{r.id}` [{r.status}]**: {r.message}")
            lines.append(f"  - Inputs: {inp_str}")
            lines.append(f"  - Actual outputs: {out_str}")
            if r.expected_valid_outputs is not None:
                exp_str = ", ".join(f"`{k}={v}`" for k, v in r.expected_valid_outputs.items())
                lines.append(f"  - Valid expected outputs (Z3 witness): {exp_str}")
            if r.violated_rules:
                rids = ", ".join(
                    f"`{vr['id']}`" + (f" (Req {vr['requirement_ref']})" if vr.get("requirement_ref") else "")
                    for vr in r.violated_rules
                )
                lines.append(f"  - Violated spec rules / axioms: {rids}")
    return "\n".join(lines) + "\n"


def _sanitize_id(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", raw).strip("_")


def render_pytest_scaffold(
    model: SpecModel,
    cases: list[SymbolicTestCase],
    *,
    vectors_json_path: str | None = None,
) -> str:
    """Generate a ready-to-wire pytest conformance test file from Z3 symbolic test cases."""
    in_vars = [v for v in model.variables if v.role in ("input", "event", "pre_state")]
    out_vars = [v for v in model.variables if v.role == "output"]
    in_doc = "\n".join(
        f"        - {v.name} ({v.type}): {v.description or v.role}" for v in in_vars
    ) or "        (none)"
    out_doc = "\n".join(
        f"        - {v.name} ({v.type}): {v.description or v.role}" for v in out_vars
    ) or "        (none)"

    if vectors_json_path:
        load_block = (
            f"VECTORS_PATH = Path({vectors_json_path!r})\n"
            f"CONFORMANCE_CASES = json.loads(VECTORS_PATH.read_text(encoding='utf-8'))['test_cases']\n"
        )
        extra_imports = "import json\nfrom pathlib import Path\n"
    else:
        cases_payload = json.dumps([c.to_dict() for c in cases], indent=2)
        load_block = f"CONFORMANCE_CASES: list[dict[str, Any]] = {cases_payload}\n"
        extra_imports = ""

    return f'''"""Auto-generated Z3 conformance test suite for `{model.feature_name}`.

Generated from a formally verified `spec_model.json` via `ar-test-conformance`.
Wire `evaluate_sut(inputs)` to your real implementation and run `pytest`.
"""

from __future__ import annotations

{extra_imports}from typing import Any

import pytest

{load_block}

def evaluate_sut(inputs: dict[str, Any]) -> dict[str, Any]:
    """Adapter calling the real system under test (SUT).

    Expected input keys:
{in_doc}

    Expected output keys to return:
{out_doc}
    """
    raise NotImplementedError(
        "Wire evaluate_sut(inputs) to your implementation of '{model.feature_name}'."
    )


def _case_id(case: dict[str, Any]) -> str:
    return f"{{case['id']}}_{{case['trigger_kind']}}_{{_sanitize(case['target'])}}"


def _sanitize(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in text).strip("_")


@pytest.mark.parametrize("case", CONFORMANCE_CASES, ids=_case_id)
def test_spec_conformance(case: dict[str, Any]) -> None:
    """Assert implementation output matches the Z3-verified specification scenario."""
    actual = evaluate_sut(dict(case["inputs"]))
    expected = case["outputs"]
    for key, exp_val in expected.items():
        assert key in actual, (
            f"[{{case['id']}} / {{case['target']}}] Missing output key '{{key}}' "
            f"for inputs={{case['inputs']}}"
        )
        act_val = actual[key]
        if isinstance(exp_val, float):
            assert act_val == pytest.approx(exp_val, rel=1e-4, abs=1e-4), (
                f"[{{case['id']}} / {{case['target']}}] Output '{{key}}' mismatch: "
                f"got {{act_val!r}}, expected ~{{exp_val!r}} for inputs={{case['inputs']}}"
            )
        else:
            assert act_val == exp_val, (
                f"[{{case['id']}} / {{case['target']}}] Output '{{key}}' mismatch: "
                f"got {{act_val!r}}, expected {{exp_val!r}} for inputs={{case['inputs']}}"
            )
'''
