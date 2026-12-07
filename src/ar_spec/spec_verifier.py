"""Sound Z3-backed specification verifier.

Checks performed:
1. Background axiom satisfiability (+ unsat core)
2. Full model satisfiability (+ unsat core)
3. Per-rule non-vacuity: guard reachability (dead rules) & firing consistency (contradicted rules)
4. Pairwise guard overlap, postcondition conflict (with concrete witness + unsat core), & subsumption
5. Scoped guard completeness with input-projected blocking clauses (multi-gap enumeration)
6. Optional output determinism / under-specification check
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import z3

from ar_spec.schema import (
    AxiomDef,
    CompletenessScope,
    RuleDef,
    SpecModel,
    VariableDef,
)
from ar_spec.sexpr import extract_free_symbols, rename_symbols
from ar_spec.smt_compiler import CompiledModel, compile_model, extract_assignment


@dataclass
class VerificationReport:
    feature_name: str
    axiom_consistency: str  # "sat" | "unsat" | "unknown"
    axiom_unsat_core: list[str] = field(default_factory=list)
    model_consistency: str = "unknown"  # "sat" | "unsat" | "unknown"
    model_unsat_core: list[str] = field(default_factory=list)
    total_axioms: int = 0
    total_rules: int = 0
    dead_rules: list[dict[str, Any]] = field(default_factory=list)
    contradicted_rules: list[dict[str, Any]] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    subsumptions: list[dict[str, Any]] = field(default_factory=list)
    benign_overlaps: list[dict[str, Any]] = field(default_factory=list)
    completeness_gaps: list[dict[str, Any]] = field(default_factory=list)
    determinism_status: str = "skipped"  # "skipped" | "deterministic" | "non_deterministic" | "unknown"
    determinism_counterexample: dict[str, Any] | None = None

    @property
    def passed(self) -> bool:
        return (
            self.axiom_consistency == "sat"
            and self.model_consistency == "sat"
            and len(self.dead_rules) == 0
            and len(self.contradicted_rules) == 0
            and len(self.conflicts) == 0
            and len(self.completeness_gaps) == 0
            and self.determinism_status in ("skipped", "deterministic")
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "feature_name": self.feature_name,
            "passed": self.passed,
            "summary": {
                "axiom_consistency": self.axiom_consistency,
                "model_consistency": self.model_consistency,
                "total_axioms": self.total_axioms,
                "total_rules": self.total_rules,
                "dead_rule_count": len(self.dead_rules),
                "contradicted_rule_count": len(self.contradicted_rules),
                "conflict_count": len(self.conflicts),
                "subsumption_count": len(self.subsumptions),
                "benign_overlap_count": len(self.benign_overlaps),
                "gap_count": len(self.completeness_gaps),
                "determinism_status": self.determinism_status,
            },
            "axiom_unsat_core": self.axiom_unsat_core,
            "model_unsat_core": self.model_unsat_core,
            "dead_rules": self.dead_rules,
            "contradicted_rules": self.contradicted_rules,
            "conflicts": self.conflicts,
            "subsumptions": self.subsumptions,
            "benign_overlaps": self.benign_overlaps,
            "completeness_gaps": self.completeness_gaps,
            "determinism_counterexample": self.determinism_counterexample,
        }


def _new_solver(ctx: z3.Context, timeout_ms: int, *, unsat_core: bool = True) -> z3.Solver:
    s = z3.Solver(ctx=ctx)
    s.set("timeout", timeout_ms)
    if unsat_core:
        s.set("unsat_core", True)
    return s


def _core_names(solver: z3.Solver, *, exclude: set[str] | None = None) -> list[str]:
    excl = exclude or set()
    return sorted(str(c) for c in solver.unsat_core() if str(c) not in excl)


def _add_axioms(solver: z3.Solver, compiled: CompiledModel) -> None:
    for ax_id, expr in compiled.axioms.items():
        solver.assert_and_track(expr, ax_id)


def _add_all_rules(solver: z3.Solver, compiled: CompiledModel) -> None:
    for rule_id, expr in compiled.implications.items():
        solver.assert_and_track(expr, rule_id)


def verify_spec_model(
    model: SpecModel,
    *,
    max_gaps_per_scope: int = 5,
    check_determinism: bool = False,
    timeout_ms: int = 10000,
) -> VerificationReport:
    """Execute the full suite of mathematically sound Z3 checks on SpecModel."""
    compiled = compile_model(model)
    report = VerificationReport(
        feature_name=model.feature_name,
        axiom_consistency="unknown",
        total_axioms=len(model.background_axioms),
        total_rules=len(model.rules),
    )
    input_names = model.input_variable_names()
    proj_names = input_names if input_names else [v.name for v in model.variables]

    # 1. Background Axiom Consistency
    s_ax = _new_solver(compiled.ctx, timeout_ms)
    _add_axioms(s_ax, compiled)
    res_ax = s_ax.check()
    report.axiom_consistency = str(res_ax)
    if res_ax == z3.unsat:
        report.axiom_unsat_core = _core_names(s_ax)
        report.model_consistency = "unsat"
        report.model_unsat_core = list(report.axiom_unsat_core)
        return report

    # 2. Full Model Consistency
    s_all = _new_solver(compiled.ctx, timeout_ms)
    _add_axioms(s_all, compiled)
    _add_all_rules(s_all, compiled)
    res_all = s_all.check()
    report.model_consistency = str(res_all)
    if res_all == z3.unsat:
        report.model_unsat_core = _core_names(s_all)
        return report

    # 3. Per-Rule Non-Vacuity & Firing Consistency
    reachable_rules: set[str] = set()
    for rule in model.rules:
        guard = compiled.guards[rule.id]

        # 3a. Guard Reachability: sat(BA ∧ G_i)
        s_guard = _new_solver(compiled.ctx, timeout_ms)
        _add_axioms(s_guard, compiled)
        s_guard.assert_and_track(guard, f"__guard_{rule.id}")
        res_g = s_guard.check()
        if res_g == z3.unsat:
            report.dead_rules.append(
                {
                    "rule_id": rule.id,
                    "requirement_ref": rule.requirement_ref,
                    "description": rule.description,
                    "guard": rule.guard,
                    "blocking_axioms": _core_names(s_guard, exclude={f"__guard_{rule.id}"}),
                }
            )
            continue
        reachable_rules.add(rule.id)

        # 3b. Firing Consistency: sat(BA ∧ G_i ∧ ∧_k (G_k => P_k))
        s_fire = _new_solver(compiled.ctx, timeout_ms)
        _add_axioms(s_fire, compiled)
        _add_all_rules(s_fire, compiled)
        s_fire.assert_and_track(guard, f"__guard_{rule.id}")
        res_f = s_fire.check()
        if res_f == z3.unsat:
            report.contradicted_rules.append(
                {
                    "rule_id": rule.id,
                    "requirement_ref": rule.requirement_ref,
                    "description": rule.description,
                    "guard": rule.guard,
                    "unsat_core": _core_names(s_fire, exclude={f"__guard_{rule.id}"}),
                }
            )

    # 4. Pairwise Guard Overlap, Postcondition Conflict, & Subsumption
    conditional_rules = [
        r for r in model.rules if not r.is_ubiquitous and r.id in reachable_rules
    ]
    for i in range(len(conditional_rules)):
        for j in range(i + 1, len(conditional_rules)):
            ri, rj = conditional_rules[i], conditional_rules[j]
            gi, gj = compiled.guards[ri.id], compiled.guards[rj.id]
            pi, pj = compiled.postconditions[ri.id], compiled.postconditions[rj.id]

            # 4a. Can both guards fire simultaneously under BA?
            s_ov = _new_solver(compiled.ctx, timeout_ms, unsat_core=False)
            for expr in compiled.axioms.values():
                s_ov.add(expr)
            s_ov.add(gi, gj)
            if s_ov.check() != z3.sat:
                continue

            overlap_witness = extract_assignment(
                s_ov.model(), compiled.variables, only_names=proj_names
            )

            # 4b. Verify each rule can still satisfy its own postcondition when both guards hold
            # (rules out chained stage-1 -> stage-2 false positives where P_i falsifies G_j).
            s_i = _new_solver(compiled.ctx, timeout_ms, unsat_core=False)
            for expr in compiled.axioms.values():
                s_i.add(expr)
            s_i.add(gi, gj, pi)
            if s_i.check() != z3.sat:
                continue

            s_j = _new_solver(compiled.ctx, timeout_ms, unsat_core=False)
            for expr in compiled.axioms.values():
                s_j.add(expr)
            s_j.add(gi, gj, pj)
            if s_j.check() != z3.sat:
                continue

            # 4c. When both fire, can both postconditions hold simultaneously under BA?
            s_conf = _new_solver(compiled.ctx, timeout_ms)
            _add_axioms(s_conf, compiled)
            s_conf.assert_and_track(gi, f"guard:{ri.id}")
            s_conf.assert_and_track(gj, f"guard:{rj.id}")
            s_conf.assert_and_track(pi, f"post:{ri.id}")
            s_conf.assert_and_track(pj, f"post:{rj.id}")
            res_conf = s_conf.check()
            if res_conf == z3.unsat:
                report.conflicts.append(
                    {
                        "rule_a": ri.id,
                        "rule_b": rj.id,
                        "description_a": ri.description,
                        "description_b": rj.description,
                        "overlap_witness": overlap_witness,
                        "unsat_core": _core_names(s_conf),
                    }
                )
            elif res_conf == z3.sat:
                subsumed = _check_subsumption(compiled, ri, rj, timeout_ms)
                if subsumed is not None:
                    report.subsumptions.append(subsumed)
                else:
                    report.benign_overlaps.append(
                        {
                            "rule_a": ri.id,
                            "rule_b": rj.id,
                            "sample_witness": overlap_witness,
                        }
                    )

    # 5. Scoped Guard Completeness with Input-Projected Blocking Clauses
    scopes = list(model.completeness_scopes)
    if not scopes and conditional_rules:
        scopes = [
            CompletenessScope(
                id="DEFAULT_GLOBAL",
                description="Default scope covering all conditional rules",
                precondition="true",
                rule_ids=[r.id for r in conditional_rules],
            )
        ]

    for cs in scopes:
        valid_rids = [rid for rid in cs.rule_ids if rid in compiled.guards]
        if not valid_rids:
            continue
        s_comp = _new_solver(compiled.ctx, timeout_ms, unsat_core=False)
        for expr in compiled.axioms.values():
            s_comp.add(expr)
        if cs.id in compiled.scope_preconditions:
            s_comp.add(compiled.scope_preconditions[cs.id])
        disjunction = (
            compiled.guards[valid_rids[0]]
            if len(valid_rids) == 1
            else z3.Or([compiled.guards[rid] for rid in valid_rids])
        )
        s_comp.add(z3.Not(disjunction, ctx=compiled.ctx))

        # Project gap reporting and blocking clauses onto relevant scope input variables
        # so unrelated inputs (e.g. unused or other-domain vars) cannot create duplicate gaps.
        rule_map = model.rule_map()
        scope_syms = extract_free_symbols(cs.precondition)
        for rid in valid_rids:
            scope_syms |= extract_free_symbols(rule_map[rid].guard)
        scope_proj_names = [n for n in proj_names if n in scope_syms] or proj_names
        proj_refs = [compiled.variables[name] for name in scope_proj_names if name in compiled.variables]

        for gap_idx in range(max_gaps_per_scope):
            if s_comp.check() != z3.sat:
                break
            z3_m = s_comp.model()
            uncovered_inputs = extract_assignment(
                z3_m, compiled.variables, only_names=scope_proj_names
            )
            report.completeness_gaps.append(
                {
                    "scope_id": cs.id,
                    "scope_description": cs.description,
                    "gap_index": gap_idx + 1,
                    "uncovered_inputs": uncovered_inputs,
                }
            )

            # Project blocking clause onto input/event/pre_state variables
            block_terms: list[z3.BoolRef] = []
            can_block = True
            for ref in proj_refs:
                val = z3_m.eval(ref, model_completion=True)
                if z3.is_algebraic_value(val):
                    can_block = False
                    break
                block_terms.append(ref != val)
            if not can_block or not block_terms:
                break
            s_comp.add(z3.Or(block_terms))

    # 6. Output Determinism / Under-Specification Check (opt-in)
    if check_determinism and model.output_variable_names():
        det_status, det_ce = _check_determinism(model, timeout_ms)
        report.determinism_status = det_status
        report.determinism_counterexample = det_ce

    return report


def _check_subsumption(
    compiled: CompiledModel,
    ri: RuleDef,
    rj: RuleDef,
    timeout_ms: int,
) -> dict[str, Any] | None:
    """Check whether one rule is logically subsumed by the other under BA."""
    for sub, sup in ((ri, rj), (rj, ri)):
        g_sub, p_sub = compiled.guards[sub.id], compiled.postconditions[sub.id]
        g_sup, p_sup = compiled.guards[sup.id], compiled.postconditions[sup.id]

        # Check BA |= (g_sub => g_sup) and BA |= ((g_sub ∧ p_sup) => p_sub)
        s1 = _new_solver(compiled.ctx, timeout_ms, unsat_core=False)
        for ax in compiled.axioms.values():
            s1.add(ax)
        s1.add(g_sub, z3.Not(g_sup, ctx=compiled.ctx))
        if s1.check() != z3.unsat:
            continue

        s2 = _new_solver(compiled.ctx, timeout_ms, unsat_core=False)
        for ax in compiled.axioms.values():
            s2.add(ax)
        s2.add(g_sub, p_sup, z3.Not(p_sub, ctx=compiled.ctx))
        if s2.check() == z3.unsat:
            return {
                "subsumed_rule": sub.id,
                "subsumed_by": sup.id,
                "message": f"Whenever {sub.id} fires, {sup.id} also fires and already enforces {sub.id}'s postcondition.",
            }
    return None


def _check_determinism(
    model: SpecModel,
    timeout_ms: int,
) -> tuple[str, dict[str, Any] | None]:
    """Check whether fixing all input/event/pre_state vars uniquely determines outputs."""
    out_names = model.output_variable_names()
    dup_names = model.derived_and_output_names()
    if not out_names:
        return "skipped", None

    prime_map = {name: f"{name}__prime" for name in dup_names}
    dup_set = set(dup_names)

    primed_vars = list(model.variables)
    for var in model.variables:
        if var.name in dup_set:
            primed_vars.append(
                VariableDef(
                    name=prime_map[var.name],
                    type=var.type,
                    role=var.role,
                    description=f"Primed copy of {var.name}",
                )
            )

    primed_axioms = list(model.background_axioms)
    for ax in model.background_axioms:
        if extract_free_symbols(ax.expr) & dup_set:
            primed_axioms.append(
                AxiomDef(
                    id=f"{ax.id}__prime",
                    kind=ax.kind,
                    description=ax.description,
                    expr=rename_symbols(ax.expr, prime_map),
                )
            )

    primed_rules = list(model.rules)
    for rule in model.rules:
        syms = extract_free_symbols(rule.guard) | extract_free_symbols(rule.postcondition)
        if syms & dup_set:
            primed_rules.append(
                RuleDef(
                    id=f"{rule.id}__prime",
                    requirement_ref=rule.requirement_ref,
                    ears_pattern=rule.ears_pattern,
                    description=rule.description,
                    guard=rename_symbols(rule.guard, prime_map),
                    postcondition=rename_symbols(rule.postcondition, prime_map),
                )
            )

    disagree_terms = [f"(not (= {name} {prime_map[name]}))" for name in out_names]
    disagree_expr = (
        disagree_terms[0]
        if len(disagree_terms) == 1
        else f"(or {' '.join(disagree_terms)})"
    )

    dual_model = SpecModel(
        feature_name=f"{model.feature_name}__determinism",
        datatypes=list(model.datatypes),
        variables=primed_vars,
        background_axioms=primed_axioms,
        rules=primed_rules,
    )
    compiled = compile_model(dual_model, extra_exprs={"__disagree": disagree_expr})
    s = _new_solver(compiled.ctx, timeout_ms, unsat_core=False)
    for ax in compiled.axioms.values():
        s.add(ax)
    for impl in compiled.implications.values():
        s.add(impl)
    s.add(compiled.extras["__disagree"])

    res = s.check()
    if res == z3.unsat:
        return "deterministic", None
    if res == z3.sat:
        z3_m = s.model()
        inputs = extract_assignment(
            z3_m, compiled.variables, only_names=model.input_variable_names()
        )
        outputs_a = extract_assignment(z3_m, compiled.variables, only_names=out_names)
        raw_b = extract_assignment(
            z3_m, compiled.variables, only_names=[prime_map[n] for n in out_names]
        )
        outputs_b = {name: raw_b[prime_map[name]] for name in out_names}
        return "non_deterministic", {
            "shared_inputs": inputs,
            "outputs_a": outputs_a,
            "outputs_b": outputs_b,
        }
    return "unknown", None


def render_verification_markdown(model: SpecModel, report: VerificationReport) -> str:
    """Render a plain-language verification.md report for human review."""
    status_badge = "PASSED" if report.passed else "ISSUES FOUND"
    lines: list[str] = [
        f"# Formal Verification Report: {model.feature_name}",
        "",
        f"**Overall Verdict:** `{status_badge}`",
        "",
        "## Summary",
        f"- Background axioms checked: **{report.total_axioms}** (`{report.axiom_consistency}`)",
        f"- Rules / Acceptance Criteria checked: **{report.total_rules}** (model consistency: `{report.model_consistency}`)",
        f"- Dead rules (unreachable guard): **{len(report.dead_rules)}**",
        f"- Contradicted rules (fail when firing): **{len(report.contradicted_rules)}**",
        f"- Pairwise conflicts: **{len(report.conflicts)}**",
        f"- Subsumed / redundant rules: **{len(report.subsumptions)}**",
        f"- Completeness gaps found: **{len(report.completeness_gaps)}**",
        f"- Output determinism: **`{report.determinism_status}`**",
        "",
        "## 1. Consistency & Non-Vacuity",
    ]

    if report.axiom_consistency != "sat":
        lines.append(
            f"- **Background axioms are contradictory (`{report.axiom_consistency}`).** Conflicting axioms: `{', '.join(report.axiom_unsat_core)}`."
        )
    elif report.model_consistency != "sat":
        lines.append(
            f"- **Model is globally inconsistent (`{report.model_consistency}`).** Conflicting assertions: `{', '.join(report.model_unsat_core)}`."
        )
    else:
        lines.append("- Background axioms and full model are satisfiable.")

    if report.dead_rules:
        lines.append("\n### Dead Rules (Guard Can Never Fire)")
        for dr in report.dead_rules:
            lines.append(
                f"- **`{dr['rule_id']}`** ({dr['description'] or dr['guard']}): blocked by `{', '.join(dr['blocking_axioms'])}`"
            )

    if report.contradicted_rules:
        lines.append("\n### Contradicted Rules (Fail Whenever Guard Fires)")
        for cr in report.contradicted_rules:
            lines.append(
                f"- **`{cr['rule_id']}`** ({cr['description'] or cr['guard']}): conflicts with `{', '.join(cr['unsat_core'])}`"
            )

    lines.append("\n## 2. Pairwise Conflicts & Overlaps")
    if not report.conflicts:
        lines.append("- No overlapping rules with contradictory outcomes found.")
    else:
        for cf in report.conflicts:
            witness = ", ".join(f"`{k}={v}`" for k, v in cf["overlap_witness"].items())
            lines.append(
                f"- **Conflict between `{cf['rule_a']}` and `{cf['rule_b']}`**:"
            )
            lines.append(f"  - Triggering input witness: {witness}")
            lines.append(f"  - Minimal conflicting core: `{', '.join(cf['unsat_core'])}`")

    if report.subsumptions:
        lines.append("\n### Subsumed / Redundant Rules")
        for sub in report.subsumptions:
            lines.append(f"- `{sub['subsumed_rule']}` is subsumed by `{sub['subsumed_by']}`: {sub['message']}")

    if report.benign_overlaps:
        lines.append(
            f"\n- Benign overlaps (compatible outcomes when guards both fire): {len(report.benign_overlaps)} pair(s)."
        )

    lines.append("\n## 3. Guard Completeness")
    if not report.completeness_gaps:
        lines.append("- All completeness scopes are covered with no uncovered input scenarios.")
    else:
        for gap in report.completeness_gaps:
            assign = ", ".join(f"`{k}={v}`" for k, v in gap["uncovered_inputs"].items())
            lines.append(
                f"- **Scope `{gap['scope_id']}` — Gap #{gap['gap_index']}**: No rule fires when {assign}."
            )

    lines.append("\n## 4. Output Determinism")
    if report.determinism_status == "skipped":
        lines.append("- Skipped (pass `--check-determinism` and tag output variables with `role: \"output\"` to enable).")
    elif report.determinism_status == "deterministic":
        lines.append("- Verified: every valid input uniquely determines all output variables.")
    elif report.determinism_status == "non_deterministic" and report.determinism_counterexample:
        ce = report.determinism_counterexample
        inp = ", ".join(f"`{k}={v}`" for k, v in ce["shared_inputs"].items())
        oa = ", ".join(f"`{k}={v}`" for k, v in ce["outputs_a"].items())
        ob = ", ".join(f"`{k}={v}`" for k, v in ce["outputs_b"].items())
        lines.append(f"- **Under-specified output detected!** For inputs {inp}:")
        lines.append(f"  - Allowed Output A: {oa}")
        lines.append(f"  - Allowed Output B: {ob}")
    else:
        lines.append(f"- Status: `{report.determinism_status}`")

    return "\n".join(lines) + "\n"
