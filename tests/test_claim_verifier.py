"""Tests for ARc Answer Verifier (arXiv:2511.09008 §3.2 & Algorithm 1)."""

from __future__ import annotations

from pathlib import Path

import z3

from ar_spec.claim_verifier import (
    CandidateTranslation,
    ClaimPair,
    load_candidate_translations,
    verify_claims,
)
from ar_spec.schema import load_spec_model

ROOT = Path(__file__).resolve().parents[1]


def test_arc_paper_park_admission_benchmark_reproduced(tmp_path: Path) -> None:
    """Reproduces arXiv:2511.09008 §3 flagship example that fooled Claude Sonnet 3.7 & Opus 4.1."""
    model = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")
    translations = load_candidate_translations(
        ROOT / "examples" / "park-admission" / "translations_senior_35_40.json"
    )
    res = verify_claims(model, translations, threshold=1.0, export_proofs_dir=tmp_path)

    assert res.aggregate_verdict == "SATISFIABLE"
    assert len(res.findings) == 1
    finding = res.findings[0]
    assert finding.verdict == "SATISFIABLE"
    assert finding.confidence == 1.0
    assert finding.supporting_scenario is not None
    assert finding.counterexample_scenario is not None

    # Counterexample proves the visitor CAN enter by buying 3 credit units ($35.3375 <= $35.40)!
    ce = finding.counterexample_scenario
    assert ce["isEntryAllowed"] is True
    assert ce["creditUnit"] == 3
    assert ce["customerCredits"] == 15.0
    assert ce["creditCost"] == 9.0
    assert abs(ce["finalExpense"] - 35.3375) < 1e-4

    # Supporting scenario shows entry fails without credits ($35.75 > $35.40)
    sup = finding.supporting_scenario
    assert sup["isEntryAllowed"] is False
    assert "creditUnit" in finding.differentiating_variables

    # Exported SMT2 witness files re-parse and evaluate to sat in fresh Z3
    assert len(finding.proof_files) == 2
    for pf in finding.proof_files:
        ctx = z3.Context()
        s = z3.Solver(ctx=ctx)
        s.from_string(Path(pf).read_text(encoding="utf-8"))
        assert s.check() == z3.sat


def test_valid_and_invalid_with_unsat_core_and_proof_export(tmp_path: Path) -> None:
    model = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")

    # Revised claim explicitly conditioning on creditUnit == 0 -> VALID!
    t_valid = [
        CandidateTranslation(
            translator_id=f"t{i}",
            claims=[
                ClaimPair(
                    premise="(and (= ageClass SENIOR) isLowSeason (= totalAdmissionFund 35.4) (= creditUnit 0))",
                    conclusion="(not isEntryAllowed)",
                    claim_text="Without credits, $35.40 is not enough for a senior in low season.",
                )
            ],
        )
        for i in range(3)
    ]
    res_valid = verify_claims(model, t_valid, threshold=1.0, export_proofs_dir=tmp_path / "valid")
    assert res_valid.aggregate_verdict == "VALID"
    f_val = res_valid.findings[0]
    rule_ids = {r["id"] for r in f_val.supporting_rules}
    assert {"AC1_1", "AC2_1", "AC3_1", "AC4_1", "AC4_2"} <= rule_ids
    # Independently verify exported SMT2 proof obligation is unsat
    proof_path = Path(f_val.proof_files[0])
    ctx = z3.Context()
    s = z3.Solver(ctx=ctx)
    s.from_string(proof_path.read_text(encoding="utf-8"))
    assert s.check() == z3.unsat

    # Budget $30.0 is strictly impossible even with optimal credits -> claiming isEntryAllowed is INVALID!
    t_invalid = [
        CandidateTranslation(
            translator_id=f"t{i}",
            claims=[
                ClaimPair(
                    premise="(and (= ageClass SENIOR) isLowSeason (= totalAdmissionFund 30.0))",
                    conclusion="isEntryAllowed",
                    claim_text="Yes, $30 is enough for a senior in low season.",
                )
            ],
        )
        for i in range(3)
    ]
    res_inv = verify_claims(model, t_invalid, threshold=1.0)
    assert res_inv.aggregate_verdict == "INVALID"
    assert len(res_inv.findings[0].supporting_rules) > 0


def test_impossible_verdict_reproduces_arc_ryanair_conflict() -> None:
    """Reproduces arXiv:2511.09008 Appendix 0.A.1 RyanAir denied-boarding IMPOSSIBLE finding."""
    model = load_spec_model(ROOT / "examples" / "buggy-refund-spec" / "spec_model.json")
    t_imp = [
        CandidateTranslation(
            translator_id=f"t{i}",
            claims=[
                ClaimPair(
                    premise="(and didFlightOperate (not didPassengerTravel) (= disruptionReason DENIED_BOARDING))",
                    conclusion="isRefundEligible",
                    claim_text="Flight operated, did not travel due to denied boarding -> refund eligible.",
                )
            ],
        )
        for i in range(3)
    ]
    res = verify_claims(model, t_imp, threshold=1.0)
    assert res.aggregate_verdict == "IMPOSSIBLE"
    core_ids = {r["id"] for r in res.findings[0].supporting_rules}
    assert {"AC1_1", "AC1_2"} <= core_ids


def test_redundant_translation_ambiguity_and_thresholds() -> None:
    """2/3 agree on (not isEntryAllowed), 1/3 disagrees with isEntryAllowed (ARc §3.2 example)."""
    model = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")
    premise = "(and (= ageClass SENIOR) isLowSeason (= totalAdmissionFund 35.4))"
    translations = [
        CandidateTranslation("t1", [ClaimPair(premise, "(not isEntryAllowed)")]),
        CandidateTranslation("t2", [ClaimPair(premise, "(not isEntryAllowed)")]),
        CandidateTranslation("t3", [ClaimPair(premise, "isEntryAllowed")]),
    ]

    # Strict 3/3 threshold -> both distinct claims are TRANSLATION_AMBIGUOUS with distinguishing assignment
    res_strict = verify_claims(model, translations, threshold=1.0)
    assert res_strict.aggregate_verdict == "TRANSLATION_AMBIGUOUS"
    assert all(f.verdict == "TRANSLATION_AMBIGUOUS" for f in res_strict.findings)
    amb = res_strict.findings[0].ambiguity_details
    assert amb is not None
    assert "distinguishing_assignment" in amb
    assert amb["satisfies_a"] != amb["satisfies_b"]

    # Balanced 2/3 threshold -> the 2/3 claim passes to SATISFIABLE while 1/3 stays TRANSLATION_AMBIGUOUS
    res_bal = verify_claims(model, translations, threshold=0.66)
    verdicts_by_conf = {round(f.confidence, 2): f.verdict for f in res_bal.findings}
    assert verdicts_by_conf[0.67] == "SATISFIABLE"
    assert verdicts_by_conf[0.33] == "TRANSLATION_AMBIGUOUS"


def test_alg1_non_vacuity_and_edge_verdicts() -> None:
    model = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")

    # Translator 2 emits a vacuous/contradictory premise implication (=> P false) which entails ¬P;
    # Alg. 1 non-vacuity guard (T' |/= ¬P) must NOT count t2 as agreeing with t1!
    p = "(= ageClass SENIOR)"
    t_vac = [
        CandidateTranslation("t1", [ClaimPair(p, "isEntryAllowed")]),
        CandidateTranslation("t2", [ClaimPair(p, "false")]),
    ]
    res_vac = verify_claims(model, t_vac, threshold=1.0)
    f_t1 = next(f for f in res_vac.findings if f.conclusion == "isEntryAllowed")
    assert f_t1.confidence == 0.5
    assert f_t1.verdict == "TRANSLATION_AMBIGUOUS"

    # NO_TRANSLATIONS
    res_no = verify_claims(
        model,
        [CandidateTranslation("t1", claims=[], untranslatable_spans=["What is the weather today?"])],
        threshold=0.0,
    )
    assert res_no.aggregate_verdict == "NO_TRANSLATIONS"
    assert res_no.single_pass_warning is True
    assert "What is the weather today?" in res_no.untranslatable_spans

    # TOO_COMPLEX
    res_tc = verify_claims(
        model,
        [CandidateTranslation("t1", claims=[], too_complex=True)],
        threshold=0.0,
    )
    assert res_tc.aggregate_verdict == "TOO_COMPLEX"

    # Logic warning for tautological conclusion
    res_warn = verify_claims(
        model,
        [CandidateTranslation("t1", [ClaimPair("isLowSeason", "true")])],
        threshold=0.0,
    )
    assert any("always true" in w for w in res_warn.findings[0].logic_warnings)


def test_per_translator_isolated_compilation_degrades_gracefully() -> None:
    model = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")
    valid_claim = ClaimPair(
        premise="(and (= ageClass SENIOR) isLowSeason (= totalAdmissionFund 35.4) (= creditUnit 0))",
        conclusion="(not isEntryAllowed)",
        claim_text="Without credits, $35.40 is not enough for a senior in low season.",
    )
    broken_claim = ClaimPair(
        premise="(and (= ageClass SENIOR) (> undeclaredTypoVar 0))",
        conclusion="(not isEntryAllowed)",
        claim_text="Broken translator output with typo.",
    )
    translations = [
        CandidateTranslation("t1", [valid_claim]),
        CandidateTranslation("t2", [valid_claim]),
        CandidateTranslation("t3_broken", [broken_claim]),
    ]

    # Balanced 2/3 threshold succeeds with confidence 2/3 while surfacing failed_translators
    res_bal = verify_claims(model, translations, threshold=0.66)
    assert res_bal.aggregate_verdict == "VALID"
    assert round(res_bal.findings[0].confidence, 2) == 0.67
    assert len(res_bal.failed_translators) == 1
    assert res_bal.failed_translators[0]["translator_id"] == "t3_broken"

    # Strict 3/3 threshold safely abstains with TRANSLATION_AMBIGUOUS and compilation_errors detail
    res_strict = verify_claims(model, translations, threshold=1.0)
    assert res_strict.aggregate_verdict == "TRANSLATION_AMBIGUOUS"
    amb = res_strict.findings[0].ambiguity_details
    assert amb is not None
    assert amb["translation_b"]["translator_id"] == "t3_broken"
    assert "compilation_errors" in amb["translation_b"]

    # If ALL translators fail to compile, returns structured NO_TRANSLATIONS instead of crashing
    res_all_bad = verify_claims(
        model,
        [CandidateTranslation("bad1", [broken_claim]), CandidateTranslation("bad2", [broken_claim])],
        threshold=0.66,
    )
    assert res_all_bad.aggregate_verdict == "NO_TRANSLATIONS"
    assert len(res_all_bad.failed_translators) == 2
