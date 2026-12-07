"""Tests for QF_NIRA S-expr helpers, PMC linter, chunk unification, and English renderer."""

from __future__ import annotations

from pathlib import Path

from ar_spec.english_renderer import render_expr_english, render_model_english
from ar_spec.linter import lint_spec_model, unify_chunks
from ar_spec.schema import AxiomDef, DatatypeDef, RuleDef, SpecModel, VariableDef, load_spec_model
from ar_spec.sexpr import check_qf_nira_fragment, extract_free_symbols, rename_symbols
from ar_spec.smt_compiler import render_smt2

ROOT = Path(__file__).resolve().parents[1]


def test_qf_nira_fragment_enforcement() -> None:
    assert check_qf_nira_fragment("(=> (and (> x 0) (<= y 10.5)) (= status OK))") == []
    assert check_qf_nira_fragment("(forall ((x Int)) (> x 0))")
    assert check_qf_nira_fragment('(not (= name "alice"))')
    assert check_qf_nira_fragment("(select arr 0)")
    assert check_qf_nira_fragment("(bvadd a b)")


def test_let_scoping_in_free_symbols_and_rename() -> None:
    expr = "(let ((x (+ a 1))) (+ x b))"
    assert extract_free_symbols(expr) == {"a", "b"}
    renamed = rename_symbols(expr, {"a": "a_new", "x": "SHOULD_NOT_RENAME", "b": "b_new"})
    assert "SHOULD_NOT_RENAME" not in renamed
    assert "a_new" in renamed and "b_new" in renamed


def test_linter_catches_unused_and_disjoint_and_z3_type_error() -> None:
    buggy = load_spec_model(ROOT / "examples" / "buggy-refund-spec" / "spec_model.json")
    rep = lint_spec_model(buggy, check_z3_compile=True)
    codes = {i.code for i in rep.issues}
    assert rep.ok is True  # warnings only
    assert "unused-variable" in codes
    assert "disjoint-rule-sets" in codes
    assert len(rep.rule_components) == 3

    bad_types = SpecModel(
        feature_name="type-error-demo",
        datatypes=[DatatypeDef("UnusedEnum", ["A", "B"])],
        variables=[VariableDef("flag", "Bool", "input", "a flag")],
        rules=[RuleDef("AC1", guard="flag", postcondition="(> flag 5)")],
    )
    rep_bad = lint_spec_model(bad_types, check_z3_compile=True)
    bad_codes = {i.code for i in rep_bad.issues}
    assert rep_bad.ok is False
    assert "unused-datatype" in bad_codes
    assert "z3-compile-error" in bad_codes


def test_unify_chunks_merges_aliases_collisions_and_detects_synonyms() -> None:
    c1 = SpecModel(
        feature_name="chunk1",
        variables=[
            VariableDef("userAge", "Int", "input", "Age of the visitor in years"),
            VariableDef("score", "Int", "input", "Integer risk score"),
            VariableDef("allowed", "Bool", "output", "Access granted"),
        ],
        rules=[RuleDef("R1", guard="(>= userAge 18)", postcondition="allowed")],
    )
    c2 = SpecModel(
        feature_name="chunk2",
        variables=[
            VariableDef("visitorAge", "Int", "input", "Age of the visitor in years"),
            VariableDef("score", "Real", "input", "Normalized floating risk score"),
            VariableDef("allowed", "Bool", "output", "Access granted"),
        ],
        rules=[
            RuleDef("R1", guard="(>= visitorAge 18)", postcondition="allowed"),
            RuleDef("R2", guard="(> score 0.5)", postcondition="(not allowed)"),
        ],
    )
    # Without explicit alias, visitorAge vs userAge is surfaced as a synonym candidate
    merged, meta = unify_chunks([c1, c2], feature_name="merged-auth")
    assert any(
        {cand["var_a"], cand["var_b"]} == {"userAge", "visitorAge"}
        for cand in meta["synonym_candidates"]
    )
    assert any(r["reason"].startswith("type-collision") for r in meta["renames_applied"])
    assert lint_spec_model(merged, check_z3_compile=True).ok is True

    # With explicit alias, duplicate rule R1 is dropped cleanly
    merged2, meta2 = unify_chunks(
        [c1, c2],
        feature_name="merged-auth",
        explicit_aliases={"visitorAge": "userAge"},
    )
    assert "rule:R1" in meta2["dropped_duplicates"]
    assert len(merged2.rules) == 2


def test_english_renderer_and_smt2_render() -> None:
    park = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")
    eng = render_model_english(park)
    assert "Structured English View: park-admission" in eng
    assert "IF isLowSeason, THEN admissionFee equals (0.75 * baseFee)" in eng
    assert render_expr_english("(not (= ageClass SENIOR))") == "ageClass does not equal SENIOR"

    smt2 = render_smt2(park)
    assert "(set-option :produce-unsat-cores true)" in smt2
    assert "(declare-datatype AgeClass ((CHILD) (ADULT) (SENIOR)))" in smt2
    assert ":named AC1_1" in smt2
