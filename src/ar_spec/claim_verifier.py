"""ARc Answer Verifier (AV) — arXiv:2511.09008 §3.2 & Algorithm 1.

Implements:
- Per-translator isolated compilation (degrades gracefully on single-translator syntax/type errors)
- Redundant k-way translation semantic equivalence scoring (Alg. 1)
- 7-class verdicts (aggregation precedence, most conservative finding wins):
  TOO_COMPLEX > TRANSLATION_AMBIGUOUS > NO_TRANSLATIONS > IMPOSSIBLE > INVALID > SATISFIABLE > VALID
- Unsat-core relevant policy rule extraction (IMPOSSIBLE / INVALID / VALID)
- Dual supporting & counterexample scenarios + differentiating variables (SATISFIABLE)
- Distinguishing assignment for differing translations (TRANSLATION_AMBIGUOUS)
- Independent tautology/contradiction logic warnings
- Standalone auditable SMT-LIB2 proof obligation export
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import z3

from ar_spec.schema import SpecModel
from ar_spec.sexpr import check_qf_nira_fragment
from ar_spec.smt_compiler import (
    CompiledModel,
    ModelCompilationException,
    compile_model,
    extract_assignment,
    render_smt2,
)


@dataclass(frozen=True)
class ClaimPair:
    premise: str
    conclusion: str
    claim_text: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClaimPair:
        return cls(
            premise=str(data.get("premise", "true")),
            conclusion=str(data["conclusion"]),
            claim_text=str(data.get("claim_text", "")),
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "premise": self.premise,
            "conclusion": self.conclusion,
            "claim_text": self.claim_text,
        }


@dataclass(frozen=True)
class CandidateTranslation:
    translator_id: str
    claims: list[ClaimPair] = field(default_factory=list)
    untranslatable_spans: list[str] = field(default_factory=list)
    too_complex: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any], idx: int = 0) -> CandidateTranslation:
        return cls(
            translator_id=str(data.get("translator_id", f"translator_{idx + 1}")),
            claims=[ClaimPair.from_dict(c) for c in data.get("claims", [])],
            untranslatable_spans=[str(s) for s in data.get("untranslatable_spans", [])],
            too_complex=bool(data.get("too_complex", False)),
        )


@dataclass
class ClaimFinding:
    verdict: str  # TOO_COMPLEX | TRANSLATION_AMBIGUOUS | NO_TRANSLATIONS | IMPOSSIBLE | INVALID | VALID | SATISFIABLE
    premise: str = ""
    conclusion: str = ""
    claim_text: str = ""
    confidence: float = 0.0
    agreeing_translators: list[str] = field(default_factory=list)
    total_translators: int = 0
    supporting_rules: list[dict[str, str]] = field(default_factory=list)
    supporting_scenario: dict[str, Any] | None = None
    counterexample_scenario: dict[str, Any] | None = None
    differentiating_variables: dict[str, dict[str, Any]] = field(default_factory=dict)
    ambiguity_details: dict[str, Any] | None = None
    untranslatable_spans: list[str] = field(default_factory=list)
    logic_warnings: list[str] = field(default_factory=list)
    proof_files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "verdict": self.verdict,
            "confidence": round(self.confidence, 4),
            "agreeing_translators": self.agreeing_translators,
            "total_translators": self.total_translators,
        }
        if self.claim_text:
            out["claim_text"] = self.claim_text
        if self.premise:
            out["premise"] = self.premise
        if self.conclusion:
            out["conclusion"] = self.conclusion
        if self.supporting_rules:
            out["supporting_rules"] = self.supporting_rules
        if self.supporting_scenario is not None:
            out["supporting_scenario"] = self.supporting_scenario
        if self.counterexample_scenario is not None:
            out["counterexample_scenario"] = self.counterexample_scenario
        if self.differentiating_variables:
            out["differentiating_variables"] = self.differentiating_variables
        if self.ambiguity_details is not None:
            out["ambiguity_details"] = self.ambiguity_details
        if self.untranslatable_spans:
            out["untranslatable_spans"] = self.untranslatable_spans
        if self.logic_warnings:
            out["logic_warnings"] = self.logic_warnings
        if self.proof_files:
            out["proof_files"] = self.proof_files
        return out


@dataclass
class VerificationResult:
    feature_name: str
    threshold: float
    total_translators: int
    aggregate_verdict: str
    findings: list[ClaimFinding] = field(default_factory=list)
    untranslatable_spans: list[str] = field(default_factory=list)
    failed_translators: list[dict[str, Any]] = field(default_factory=list)
    single_pass_warning: bool = False

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "feature_name": self.feature_name,
            "threshold": self.threshold,
            "total_translators": self.total_translators,
            "aggregate_verdict": self.aggregate_verdict,
            "findings": [f.to_dict() for f in self.findings],
        }
        if self.untranslatable_spans:
            out["untranslatable_spans"] = self.untranslatable_spans
        if self.failed_translators:
            out["failed_translators"] = self.failed_translators
        if self.single_pass_warning:
            out["warning"] = (
                "Single-pass mode (k=1): redundant translation equivalence was NOT checked. "
                "Use k>=3 independent translations for ARc soundness guarantees."
            )
        return out


_VERDICT_PRECEDENCE = [
    "TOO_COMPLEX",
    "TRANSLATION_AMBIGUOUS",
    "NO_TRANSLATIONS",
    "IMPOSSIBLE",
    "INVALID",
    "SATISFIABLE",
    "VALID",
]


def load_candidate_translations(path: str | Path) -> list[CandidateTranslation]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "translations" in raw:
        items = raw["translations"]
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValueError(
            f"Expected JSON list or {{'translations': [...]}} in {path}"
        )
    return [CandidateTranslation.from_dict(item, idx) for idx, item in enumerate(items)]


def _solver(ctx: z3.Context, timeout_ms: int, *, unsat_core: bool = False) -> z3.Solver:
    s = z3.Solver(ctx=ctx)
    s.set("timeout", timeout_ms)
    if unsat_core:
        s.set("unsat_core", True)
    return s


def _translation_formula(
    t_idx: int,
    t: CandidateTranslation,
    compiled: CompiledModel,
) -> z3.BoolRef:
    if not t.claims:
        return z3.BoolVal(True, ctx=compiled.ctx)
    implications = [
        z3.Implies(
            compiled.extras[f"t{t_idx}_c{c_idx}_p"],
            compiled.extras[f"t{t_idx}_c{c_idx}_c"],
        )
        for c_idx in range(len(t.claims))
    ]
    return implications[0] if len(implications) == 1 else z3.And(implications)


def _pairs_semantically_equivalent(
    ctx: z3.Context,
    p1: z3.BoolRef,
    c1: z3.BoolRef,
    p2: z3.BoolRef,
    c2: z3.BoolRef,
    timeout_ms: int,
) -> bool:
    s = _solver(ctx, timeout_ms)
    # Equivalent iff (p1 <=> p2) AND (p1 => (c1 <=> c2)) is valid
    diff_p = p1 != p2
    diff_c = z3.And(p1, c1 != c2)
    s.add(z3.Or(diff_p, diff_c))
    return s.check() == z3.unsat


def _check_logic_warnings(
    ctx: z3.Context,
    p: z3.BoolRef,
    c: z3.BoolRef,
    timeout_ms: int,
) -> list[str]:
    warnings: list[str] = []
    for label, expr in (("Premise", p), ("Conclusion", c)):
        s_taut = _solver(ctx, timeout_ms)
        s_taut.add(z3.Not(expr, ctx=ctx))
        if s_taut.check() == z3.unsat:
            warnings.append(f"{label} is always true (tautology) irrespective of policy rules.")
        s_contra = _solver(ctx, timeout_ms)
        s_contra.add(expr)
        if s_contra.check() == z3.unsat:
            warnings.append(f"{label} is always false (self-contradictory) irrespective of policy rules.")
    return warnings


def _describe_rules(model: SpecModel, core_ids: list[str]) -> list[dict[str, str]]:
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


def _export_proof_obligations(
    model: SpecModel,
    premise: str,
    conclusion: str,
    verdict: str,
    export_dir: Path,
    claim_index: int,
) -> list[str]:
    export_dir.mkdir(parents=True, exist_ok=True)
    base_smt2 = render_smt2(model, include_check_sat=False, include_unsat_core_option=True)
    written: list[str] = []

    obligations: list[tuple[str, str]] = []
    if verdict == "IMPOSSIBLE":
        obligations.append(
            (
                f"claim_{claim_index}_impossible.smt2",
                f"; Proof obligation: IMPOSSIBLE (expect unsat: M ∧ P)\n"
                f"(assert (! {premise} :named __premise))\n"
                f"(check-sat)\n(get-unsat-core)\n",
            )
        )
    elif verdict == "INVALID":
        obligations.append(
            (
                f"claim_{claim_index}_invalid.smt2",
                f"; Proof obligation: INVALID (expect unsat: M ∧ P ∧ C)\n"
                f"(assert (! {premise} :named __premise))\n"
                f"(assert (! {conclusion} :named __conclusion))\n"
                f"(check-sat)\n(get-unsat-core)\n",
            )
        )
    elif verdict == "VALID":
        obligations.append(
            (
                f"claim_{claim_index}_valid.smt2",
                f"; Proof obligation: VALID (expect unsat: M ∧ P ∧ ¬C)\n"
                f"(assert (! {premise} :named __premise))\n"
                f"(assert (! (not {conclusion}) :named __not_conclusion))\n"
                f"(check-sat)\n(get-unsat-core)\n",
            )
        )
    elif verdict == "SATISFIABLE":
        obligations.append(
            (
                f"claim_{claim_index}_supporting.smt2",
                f"; Witness obligation: SATISFIABLE supporting scenario (expect sat: M ∧ P ∧ C)\n"
                f"(assert (! {premise} :named __premise))\n"
                f"(assert (! {conclusion} :named __conclusion))\n"
                f"(check-sat)\n(get-model)\n",
            )
        )
        obligations.append(
            (
                f"claim_{claim_index}_counterexample.smt2",
                f"; Witness obligation: SATISFIABLE counterexample scenario (expect sat: M ∧ P ∧ ¬C)\n"
                f"(assert (! {premise} :named __premise))\n"
                f"(assert (! (not {conclusion}) :named __not_conclusion))\n"
                f"(check-sat)\n(get-model)\n",
            )
        )

    for fname, suffix in obligations:
        p = export_dir / fname
        p.write_text(base_smt2 + "\n" + suffix, encoding="utf-8")
        written.append(str(p))
    return written


def verify_claims(
    model: SpecModel,
    translations: list[CandidateTranslation],
    *,
    threshold: float = 1.0,
    timeout_ms: int = 10000,
    export_proofs_dir: str | Path | None = None,
) -> VerificationResult:
    """Verify k redundant translations of NL claim(s) against SpecModel (ARc AV §3.2)."""
    if not translations:
        raise ValueError("verify_claims requires at least one CandidateTranslation")

    k = len(translations)
    all_untranslatable: list[str] = []
    for t in translations:
        for span in t.untranslatable_spans:
            if span and span not in all_untranslatable:
                all_untranslatable.append(span)

    # Precedence 1: TOO_COMPLEX flagged by any translator
    if any(t.too_complex for t in translations):
        return VerificationResult(
            feature_name=model.feature_name,
            threshold=threshold,
            total_translators=k,
            aggregate_verdict="TOO_COMPLEX",
            findings=[
                ClaimFinding(
                    verdict="TOO_COMPLEX",
                    confidence=0.0,
                    total_translators=k,
                )
            ],
            untranslatable_spans=all_untranslatable,
            single_pass_warning=(k == 1),
        )

    # Precedence 3 (when no claims at all): NO_TRANSLATIONS
    total_claims = sum(len(t.claims) for t in translations)
    if total_claims == 0:
        return VerificationResult(
            feature_name=model.feature_name,
            threshold=threshold,
            total_translators=k,
            aggregate_verdict="NO_TRANSLATIONS",
            findings=[
                ClaimFinding(
                    verdict="NO_TRANSLATIONS",
                    confidence=0.0,
                    total_translators=k,
                    untranslatable_spans=all_untranslatable,
                )
            ],
            untranslatable_spans=all_untranslatable,
            single_pass_warning=(k == 1),
        )

    # 1. Verify the base SpecModel itself compiles cleanly (raises ModelCompilationException if invalid).
    compile_model(model)

    # 2. Validate & compile each translator in isolation so a syntax/type error in one
    # translator degrades voting gracefully rather than crashing the entire run.
    failed_translators: list[dict[str, Any]] = []
    failed_map: dict[int, list[str]] = {}
    extra_exprs: dict[str, str] = {}

    for t_idx, t in enumerate(translations):
        if not t.claims:
            continue
        t_errors: list[str] = []
        t_extras: dict[str, str] = {}
        for c_idx, claim in enumerate(t.claims):
            for field_name, expr in (("premise", claim.premise), ("conclusion", claim.conclusion)):
                for viol in check_qf_nira_fragment(expr):
                    t_errors.append(f"claim[{c_idx}].{field_name}: {viol}")
            t_extras[f"t{t_idx}_c{c_idx}_p"] = claim.premise
            t_extras[f"t{t_idx}_c{c_idx}_c"] = claim.conclusion

        if not t_errors:
            try:
                compile_model(model, extra_exprs=t_extras)
            except ModelCompilationException as exc:
                t_errors.extend(f"{e.item_id}.{e.field}: {e.message}" for e in exc.errors)

        if t_errors:
            failed_map[t_idx] = t_errors
            failed_translators.append(
                {
                    "translator_id": t.translator_id,
                    "errors": t_errors,
                }
            )
        else:
            extra_exprs.update(t_extras)

    # If zero valid claim expressions survived per-translator validation -> NO_TRANSLATIONS
    if not extra_exprs:
        return VerificationResult(
            feature_name=model.feature_name,
            threshold=threshold,
            total_translators=k,
            aggregate_verdict="NO_TRANSLATIONS",
            findings=[
                ClaimFinding(
                    verdict="NO_TRANSLATIONS",
                    confidence=0.0,
                    total_translators=k,
                    untranslatable_spans=all_untranslatable,
                )
            ],
            untranslatable_spans=all_untranslatable,
            failed_translators=failed_translators,
            single_pass_warning=(k == 1),
        )

    # Compile SpecModel + all valid candidate (premise, conclusion) expressions in one Z3 Context
    compiled = compile_model(model, extra_exprs=extra_exprs)
    phi_list: list[z3.BoolRef | None] = [
        None if t_idx in failed_map else _translation_formula(t_idx, t, compiled)
        for t_idx, t in enumerate(translations)
    ]

    # Algorithm 1: Score every valid <P, C> across all k translators (failed translators count as disagreeing)
    scored_unique: list[dict[str, Any]] = []
    for t_idx, t in enumerate(translations):
        if t_idx in failed_map:
            continue
        for c_idx, claim in enumerate(t.claims):
            p_ref = compiled.extras[f"t{t_idx}_c{c_idx}_p"]
            c_ref = compiled.extras[f"t{t_idx}_c{c_idx}_c"]

            # Deduplicate semantically equivalent <P, C>
            already_seen = False
            for existing in scored_unique:
                if _pairs_semantically_equivalent(
                    compiled.ctx,
                    p_ref,
                    c_ref,
                    existing["p_ref"],
                    existing["c_ref"],
                    timeout_ms,
                ):
                    already_seen = True
                    break
            if already_seen:
                continue

            agreeing_ids: list[str] = []
            disagreeing_indices: list[int] = []
            for other_idx, other_t in enumerate(translations):
                phi = phi_list[other_idx]
                if phi is None:
                    disagreeing_indices.append(other_idx)
                    continue
                # Check T' |= (P => C)  iff unsat(phi ∧ P ∧ ¬C)
                s_ent = _solver(compiled.ctx, timeout_ms)
                s_ent.add(phi, p_ref, z3.Not(c_ref, ctx=compiled.ctx))
                entails = s_ent.check() == z3.unsat

                # Check T' |/= ¬P  iff sat(phi ∧ P) (non-vacuity)
                s_nv = _solver(compiled.ctx, timeout_ms)
                s_nv.add(phi, p_ref)
                non_vacuous = s_nv.check() == z3.sat

                if entails and non_vacuous:
                    agreeing_ids.append(other_t.translator_id)
                else:
                    disagreeing_indices.append(other_idx)

            scored_unique.append(
                {
                    "src_t_idx": t_idx,
                    "claim": claim,
                    "p_ref": p_ref,
                    "c_ref": c_ref,
                    "confidence": len(agreeing_ids) / k,
                    "agreeing_ids": agreeing_ids,
                    "disagreeing_indices": disagreeing_indices,
                }
            )

    findings: list[ClaimFinding] = []
    proof_dir = Path(export_proofs_dir) if export_proofs_dir is not None else None

    for idx, entry in enumerate(scored_unique, start=1):
        claim: ClaimPair = entry["claim"]
        p_ref: z3.BoolRef = entry["p_ref"]
        c_ref: z3.BoolRef = entry["c_ref"]
        conf: float = entry["confidence"]
        agreeing_ids: list[str] = entry["agreeing_ids"]
        disagreeing_indices: list[int] = entry["disagreeing_indices"]

        warnings = _check_logic_warnings(compiled.ctx, p_ref, c_ref, timeout_ms)

        # Precedence 2: TRANSLATION_AMBIGUOUS
        if conf + 1e-9 < threshold:
            ambiguity_details: dict[str, Any] = {
                "translation_a": {
                    "translator_id": translations[entry["src_t_idx"]].translator_id,
                    "claims": [c.to_dict() for c in translations[entry["src_t_idx"]].claims],
                }
            }
            if disagreeing_indices:
                # Prefer a compiled disagreeing translator for distinguishing assignment;
                # fall back to a failed translator with its compilation errors.
                valid_disagree = [i for i in disagreeing_indices if i not in failed_map]
                d_idx = valid_disagree[0] if valid_disagree else disagreeing_indices[0]
                ambiguity_details["translation_b"] = {
                    "translator_id": translations[d_idx].translator_id,
                    "claims": [c.to_dict() for c in translations[d_idx].claims],
                }
                if d_idx in failed_map:
                    ambiguity_details["translation_b"]["compilation_errors"] = failed_map[d_idx]
                else:
                    # Find assignment satisfiable in one translation but not the other
                    phi_a = phi_list[entry["src_t_idx"]]
                    phi_b = phi_list[d_idx]
                    assert phi_a is not None and phi_b is not None
                    s_diff = _solver(compiled.ctx, timeout_ms)
                    s_diff.add(z3.Or(z3.And(phi_a, z3.Not(phi_b, ctx=compiled.ctx)), z3.And(z3.Not(phi_a, ctx=compiled.ctx), phi_b)))
                    if s_diff.check() == z3.sat:
                        z3_m = s_diff.model()
                        ambiguity_details["distinguishing_assignment"] = extract_assignment(
                            z3_m, compiled.variables
                        )
                        ambiguity_details["satisfies_a"] = z3.is_true(
                            z3_m.eval(phi_a, model_completion=True)
                        )
                        ambiguity_details["satisfies_b"] = z3.is_true(
                            z3_m.eval(phi_b, model_completion=True)
                        )

            findings.append(
                ClaimFinding(
                    verdict="TRANSLATION_AMBIGUOUS",
                    premise=claim.premise,
                    conclusion=claim.conclusion,
                    claim_text=claim.claim_text,
                    confidence=conf,
                    agreeing_translators=agreeing_ids,
                    total_translators=k,
                    ambiguity_details=ambiguity_details,
                    logic_warnings=warnings,
                )
            )
            continue

        # Helper to build tracked policy solver for M
        def _policy_solver() -> z3.Solver:
            s = _solver(compiled.ctx, timeout_ms, unsat_core=True)
            for ax_id, ax_expr in compiled.axioms.items():
                s.assert_and_track(ax_expr, ax_id)
            for r_id, r_expr in compiled.implications.items():
                s.assert_and_track(r_expr, r_id)
            return s

        # Precedence 4: IMPOSSIBLE (M |= ¬P  iff unsat(M ∧ P))
        s_imp = _policy_solver()
        s_imp.assert_and_track(p_ref, "__premise")
        res_imp = s_imp.check()
        if res_imp == z3.unknown:
            findings.append(
                ClaimFinding(
                    verdict="TOO_COMPLEX",
                    premise=claim.premise,
                    conclusion=claim.conclusion,
                    claim_text=claim.claim_text,
                    confidence=conf,
                    agreeing_translators=agreeing_ids,
                    total_translators=k,
                    logic_warnings=warnings,
                )
            )
            continue
        if res_imp == z3.unsat:
            core = sorted(str(x) for x in s_imp.unsat_core() if not str(x).startswith("__"))
            proofs = (
                _export_proof_obligations(model, claim.premise, claim.conclusion, "IMPOSSIBLE", proof_dir, idx)
                if proof_dir
                else []
            )
            findings.append(
                ClaimFinding(
                    verdict="IMPOSSIBLE",
                    premise=claim.premise,
                    conclusion=claim.conclusion,
                    claim_text=claim.claim_text,
                    confidence=conf,
                    agreeing_translators=agreeing_ids,
                    total_translators=k,
                    supporting_rules=_describe_rules(model, core),
                    logic_warnings=warnings,
                    proof_files=proofs,
                )
            )
            continue

        # Precedence 5: INVALID (M ∧ P |= ¬C  iff unsat(M ∧ P ∧ C))
        s_inv = _policy_solver()
        s_inv.assert_and_track(p_ref, "__premise")
        s_inv.assert_and_track(c_ref, "__conclusion")
        res_inv = s_inv.check()
        if res_inv == z3.unknown:
            findings.append(
                ClaimFinding(
                    verdict="TOO_COMPLEX",
                    premise=claim.premise,
                    conclusion=claim.conclusion,
                    claim_text=claim.claim_text,
                    confidence=conf,
                    agreeing_translators=agreeing_ids,
                    total_translators=k,
                    logic_warnings=warnings,
                )
            )
            continue
        if res_inv == z3.unsat:
            core = sorted(str(x) for x in s_inv.unsat_core() if not str(x).startswith("__"))
            proofs = (
                _export_proof_obligations(model, claim.premise, claim.conclusion, "INVALID", proof_dir, idx)
                if proof_dir
                else []
            )
            findings.append(
                ClaimFinding(
                    verdict="INVALID",
                    premise=claim.premise,
                    conclusion=claim.conclusion,
                    claim_text=claim.claim_text,
                    confidence=conf,
                    agreeing_translators=agreeing_ids,
                    total_translators=k,
                    supporting_rules=_describe_rules(model, core),
                    logic_warnings=warnings,
                    proof_files=proofs,
                )
            )
            continue

        # Capture supporting scenario (M ∧ P ∧ C is sat)
        supporting_scenario = extract_assignment(s_inv.model(), compiled.variables)

        # Precedence 6: VALID (M ∧ P |= C  iff unsat(M ∧ P ∧ ¬C))
        s_val = _policy_solver()
        s_val.assert_and_track(p_ref, "__premise")
        s_val.assert_and_track(z3.Not(c_ref, ctx=compiled.ctx), "__not_conclusion")
        res_val = s_val.check()
        if res_val == z3.unknown:
            findings.append(
                ClaimFinding(
                    verdict="TOO_COMPLEX",
                    premise=claim.premise,
                    conclusion=claim.conclusion,
                    claim_text=claim.claim_text,
                    confidence=conf,
                    agreeing_translators=agreeing_ids,
                    total_translators=k,
                    logic_warnings=warnings,
                )
            )
            continue
        if res_val == z3.unsat:
            core = sorted(str(x) for x in s_val.unsat_core() if not str(x).startswith("__"))
            proofs = (
                _export_proof_obligations(model, claim.premise, claim.conclusion, "VALID", proof_dir, idx)
                if proof_dir
                else []
            )
            findings.append(
                ClaimFinding(
                    verdict="VALID",
                    premise=claim.premise,
                    conclusion=claim.conclusion,
                    claim_text=claim.claim_text,
                    confidence=conf,
                    agreeing_translators=agreeing_ids,
                    total_translators=k,
                    supporting_rules=_describe_rules(model, core),
                    logic_warnings=warnings,
                    proof_files=proofs,
                )
            )
            continue

        # Precedence 7: SATISFIABLE (both M ∧ P ∧ C and M ∧ P ∧ ¬C are sat)
        counterexample_scenario = extract_assignment(s_val.model(), compiled.variables)
        diff_vars = {
            name: {
                "supporting": supporting_scenario[name],
                "counterexample": counterexample_scenario[name],
            }
            for name in supporting_scenario
            if supporting_scenario[name] != counterexample_scenario.get(name)
        }
        proofs = (
            _export_proof_obligations(model, claim.premise, claim.conclusion, "SATISFIABLE", proof_dir, idx)
            if proof_dir
            else []
        )
        findings.append(
            ClaimFinding(
                verdict="SATISFIABLE",
                premise=claim.premise,
                conclusion=claim.conclusion,
                claim_text=claim.claim_text,
                confidence=conf,
                agreeing_translators=agreeing_ids,
                total_translators=k,
                supporting_scenario=supporting_scenario,
                counterexample_scenario=counterexample_scenario,
                differentiating_variables=diff_vars,
                logic_warnings=warnings,
                proof_files=proofs,
            )
        )

    # Aggregate verdict follows strict ARc precedence (most conservative finding wins)
    verdicts_present = {f.verdict for f in findings}
    if all_untranslatable and not verdicts_present:
        agg = "NO_TRANSLATIONS"
    else:
        agg = "VALID"
        for candidate in _VERDICT_PRECEDENCE:
            if candidate in verdicts_present:
                agg = candidate
                break

    return VerificationResult(
        feature_name=model.feature_name,
        threshold=threshold,
        total_translators=k,
        aggregate_verdict=agg,
        findings=findings,
        untranslatable_spans=all_untranslatable,
        failed_translators=failed_translators,
        single_pass_warning=(k == 1),
    )
