"""Tests for sound Z3 specification verification."""

from __future__ import annotations

from pathlib import Path

from ar_spec.schema import AxiomDef, CompletenessScope, DatatypeDef, RuleDef, SpecModel, VariableDef, load_spec_model
from ar_spec.spec_verifier import render_verification_markdown, verify_spec_model

ROOT = Path(__file__).resolve().parents[1]


def test_buggy_refund_spec_catches_all_soundness_bugs() -> None:
    """Model is globally SAT, yet has vacuous conflict, dead rule, gap, & non-determinism."""
    model = load_spec_model(ROOT / "examples" / "buggy-refund-spec" / "spec_model.json")
    rep = verify_spec_model(model, max_gaps_per_scope=3, check_determinism=True)

    # Global model is satisfiable (a naive bare check-sat would falsely report consistent + 0 conflicts)
    assert rep.axiom_consistency == "sat"
    assert rep.model_consistency == "sat"
    assert rep.passed is False

    # 1. Catches dead rule AC2_1 blocked by BA0
    dead_ids = {d["rule_id"] for d in rep.dead_rules}
    assert "AC2_1" in dead_ids
    ac2_1 = next(d for d in rep.dead_rules if d["rule_id"] == "AC2_1")
    assert "BA0" in ac2_1["blocking_axioms"]

    # 2. Catches vacuous pairwise conflict between AC1_1 and AC1_2 with concrete witness
    conflict_pairs = {(c["rule_a"], c["rule_b"]) for c in rep.conflicts}
    assert ("AC1_1", "AC1_2") in conflict_pairs
    cf = next(c for c in rep.conflicts if (c["rule_a"], c["rule_b"]) == ("AC1_1", "AC1_2"))
    assert cf["overlap_witness"]["didFlightOperate"] is True
    assert cf["overlap_witness"]["didPassengerTravel"] is False
    assert cf["overlap_witness"]["disruptionReason"] == "DENIED_BOARDING"

    # 3. Catches completeness gaps in CS_REFUND_DECISION (multiple distinct gaps via blocking clauses)
    assert len(rep.completeness_gaps) >= 1
    first_gap = rep.completeness_gaps[0]["uncovered_inputs"]
    assert first_gap["didPassengerTravel"] is False
    assert first_gap["didFlightOperate"] is False
    assert first_gap["disruptionReason"] != "DENIED_BOARDING"
    assert first_gap["delayHours"] < 5

    # 4. Catches output non-determinism on processingTier for non-VIPs
    assert rep.determinism_status == "non_deterministic"
    assert rep.determinism_counterexample is not None
    assert rep.determinism_counterexample["shared_inputs"]["isVip"] is False
    assert (
        rep.determinism_counterexample["outputs_a"]["processingTier"]
        != rep.determinism_counterexample["outputs_b"]["processingTier"]
    )

    md = render_verification_markdown(model, rep)
    assert "ISSUES FOUND" in md
    assert "AC1_1" in md and "AC1_2" in md and "AC2_1" in md


def test_park_admission_spec_passes_all_checks_and_is_deterministic() -> None:
    model = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")
    rep = verify_spec_model(model, check_determinism=True)
    assert rep.passed is True
    assert rep.axiom_consistency == "sat"
    assert rep.model_consistency == "sat"
    assert rep.dead_rules == []
    assert rep.contradicted_rules == []
    assert rep.conflicts == []
    assert rep.completeness_gaps == []
    assert rep.determinism_status == "deterministic"


def test_contradicted_axioms_return_unsat_core() -> None:
    model = SpecModel(
        feature_name="bad-axioms",
        variables=[VariableDef("x", "Int", "input", "param")],
        background_axioms=[
            AxiomDef("BA0", "(> x 10)", "domain"),
            AxiomDef("BA1", "(< x 5)", "domain"),
            AxiomDef("BA2", "(>= x 0)", "domain"),
        ],
    )
    rep = verify_spec_model(model)
    assert rep.axiom_consistency == "unsat"
    assert rep.passed is False
    assert set(rep.axiom_unsat_core) == {"BA0", "BA1"}


def test_contradicted_rule_against_ubiquitous_rule_and_subsumption() -> None:
    model = SpecModel(
        feature_name="contradicted-and-subsumed",
        variables=[
            VariableDef("ev_a", "Bool", "event", "event a"),
            VariableDef("ev_b", "Bool", "event", "event b"),
            VariableDef("level", "Int", "input", "level"),
            VariableDef("out", "Int", "output", "output"),
        ],
        background_axioms=[AxiomDef("BA0", "(>= level 0)", "domain")],
        rules=[
            RuleDef("U1", guard="true", postcondition="(>= out 0)", ears_pattern="ubiquitous"),
            # Guard ev_a is reachable under BA0, but postcondition (< out 0) contradicts U1!
            RuleDef("AC_BAD", guard="ev_a", postcondition="(< out 0)", ears_pattern="event-driven"),
            # AC_SUB is strictly subsumed by AC_SUP
            RuleDef("AC_SUP", guard="(and ev_b (>= level 5))", postcondition="(= out 10)"),
            RuleDef("AC_SUB", guard="(and ev_b (>= level 10))", postcondition="(= out 10)"),
        ],
        completeness_scopes=[],
    )
    rep = verify_spec_model(model)
    assert rep.model_consistency == "sat"  # vacuous via ev_a = false!
    assert any(c["rule_id"] == "AC_BAD" and "U1" in c["unsat_core"] for c in rep.contradicted_rules)
    assert any(
        s["subsumed_rule"] == "AC_SUB" and s["subsumed_by"] == "AC_SUP"
        for s in rep.subsumptions
    )


def test_multi_gap_enumeration_produces_distinct_uncovered_inputs() -> None:
    model = SpecModel(
        feature_name="multi-gap",
        datatypes=[DatatypeDef("Mode", ["M0", "M1", "M2", "M3"])],
        variables=[
            VariableDef("mode", "Mode", "input", "operating mode"),
            VariableDef("ok", "Bool", "output", "result"),
        ],
        rules=[RuleDef("AC1", guard="(= mode M0)", postcondition="ok")],
        completeness_scopes=[
            CompletenessScope("CS1", "Cover all modes", ["AC1"], precondition="true")
        ],
    )
    rep = verify_spec_model(model, max_gaps_per_scope=5)
    uncovered_modes = {g["uncovered_inputs"]["mode"] for g in rep.completeness_gaps}
    assert uncovered_modes == {"M1", "M2", "M3"}
