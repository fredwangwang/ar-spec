"""Tests for spec-code-test conformance vector generation, pytest scaffold, and Z3 oracle."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ar_spec.cli_test_conformance import main as conformance_cli_main
from ar_spec.conformance import (
    check_execution_results,
    render_conformance_markdown,
)
from ar_spec.schema import DatatypeDef, RuleDef, SpecModel, VariableDef, load_spec_model
from ar_spec.test_generator import generate_symbolic_tests

ROOT = Path(__file__).resolve().parents[1]


def _reference_park_admission(inputs: dict) -> dict:
    """Faithful Python implementation of the park-admission policy."""
    base_fee = 50.0
    admission_fee = 0.75 * base_fee if inputs["isLowSeason"] else base_fee
    if inputs["ageClass"] == "SENIOR":
        discount_rate = 0.4 if inputs["creditUnit"] == 0 else 0.25
    else:
        discount_rate = 0.0
    processing_fee = 10.0 if discount_rate > 0.0 else 0.0
    fee_after_discount = admission_fee * (1.0 - discount_rate) + processing_fee
    customer_credits = 5.0 * inputs["creditUnit"]
    credit_cost = 3.0 * inputs["creditUnit"]
    cash_amount = fee_after_discount - customer_credits
    pre_tax_expense = cash_amount + credit_cost
    final_expense = 1.1 * pre_tax_expense
    return {"isEntryAllowed": inputs["totalAdmissionFund"] >= final_expense}


def test_generate_conformance_vectors_includes_negations_and_adaptive_real_deltas() -> None:
    model = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")
    cases = generate_symbolic_tests(model, max_tests=40, include_negations=True)
    kinds = {c.trigger_kind for c in cases}
    assert "rule_activation" in kinds
    assert "rule_negation" in kinds
    assert "enum_coverage" in kinds

    # Adaptive Real deltas should probe +-0.01 around fractional rates (e.g. 0.4 / 0.25) rather than +-0.5
    targets = [c.target for c in cases]
    assert not any("discountRate==-0.1" in t or "discountRate==-0.25" in t for t in targets)


def test_z3_oracle_check_execution_results_pass_fail_and_invalid_input() -> None:
    model = load_spec_model(ROOT / "examples" / "park-admission" / "spec_model.json")

    observations = [
        # Valid passing observation (senior, low season, $35.40, 3 credit units -> entry allowed)
        {
            "id": "OBS_PASS",
            "inputs": {
                "ageClass": "SENIOR",
                "isLowSeason": True,
                "totalAdmissionFund": 35.4,
                "creditUnit": 3,
            },
            "actual_outputs": {"isEntryAllowed": True},
        },
        # Buggy implementation output (falsely denies entry for creditUnit=3 with $35.40)
        {
            "id": "OBS_BUG",
            "inputs": {
                "ageClass": "SENIOR",
                "isLowSeason": True,
                "totalAdmissionFund": 35.4,
                "creditUnit": 3,
            },
            "actual_outputs": {"isEntryAllowed": False},
        },
        # Invalid input violating BA1 (creditUnit >= 0)
        {
            "id": "OBS_BAD_IN",
            "inputs": {
                "ageClass": "ADULT",
                "isLowSeason": False,
                "totalAdmissionFund": 60.0,
                "creditUnit": -1,
            },
            "actual_outputs": {"isEntryAllowed": True},
        },
    ]

    rep = check_execution_results(model, observations)
    assert rep.passed is False
    assert rep.passed_count == 1
    assert rep.failed_count == 1
    assert rep.invalid_input_count == 1

    by_id = {r.id: r for r in rep.results}
    assert by_id["OBS_PASS"].status == "PASS"

    bug = by_id["OBS_BUG"]
    assert bug.status == "FAIL"
    assert bug.expected_valid_outputs == {"isEntryAllowed": True}
    violated_ids = {vr["id"] for vr in bug.violated_rules}
    assert {"AC1_1", "AC2_2", "AC4_1", "AC4_2"} <= violated_ids

    bad_in = by_id["OBS_BAD_IN"]
    assert bad_in.status == "INVALID_INPUT"
    assert any(vr["id"] == "BA1" for vr in bad_in.violated_rules)

    md = render_conformance_markdown(model, rep)
    assert "FAILED" in md and "OBS_BUG" in md and "AC2_2" in md


def test_z3_oracle_accepts_all_valid_outputs_for_nondeterministic_spec() -> None:
    model = SpecModel(
        feature_name="nondet-tier",
        datatypes=[DatatypeDef("Tier", ["A", "B", "C"])],
        variables=[
            VariableDef("isVip", "Bool", "input", "VIP flag"),
            VariableDef("tier", "Tier", "output", "assigned tier"),
        ],
        rules=[
            RuleDef("R1", guard="isVip", postcondition="(or (= tier A) (= tier B))"),
        ],
    )
    rep = check_execution_results(
        model,
        [
            {"id": "T_A", "inputs": {"isVip": True}, "actual_outputs": {"tier": "A"}},
            {"id": "T_B", "inputs": {"isVip": True}, "actual_outputs": {"tier": "B"}},
            {"id": "T_C", "inputs": {"isVip": True}, "actual_outputs": {"tier": "C"}},
        ],
    )
    by_id = {r.id: r for r in rep.results}
    assert by_id["T_A"].status == "PASS"
    assert by_id["T_B"].status == "PASS"
    assert by_id["T_C"].status == "FAIL"
    assert any(vr["id"] == "R1" for vr in by_id["T_C"].violated_rules)


def test_cli_generate_and_check_results_and_pytest_scaffold(tmp_path: Path) -> None:
    model_path = ROOT / "examples" / "park-admission" / "spec_model.json"
    vectors_path = tmp_path / "vectors.json"
    pytest_file = tmp_path / "test_generated_conformance.py"
    results_path = tmp_path / "actual_results.json"
    report_md = tmp_path / "conformance.md"

    rc_gen = conformance_cli_main(
        [
            "generate",
            str(model_path),
            "--max-tests",
            "15",
            "-o",
            str(vectors_path),
            "--export-pytest",
            str(pytest_file),
        ]
    )
    assert rc_gen == 0
    assert vectors_path.is_file()
    assert pytest_file.is_file()

    # Run reference implementation on every Z3-generated input and verify with Z3 oracle CLI
    vectors = json.loads(vectors_path.read_text(encoding="utf-8"))["test_cases"]
    actuals = [
        {
            "id": tc["id"],
            "inputs": tc["inputs"],
            "actual_outputs": _reference_park_admission(tc["inputs"]),
        }
        for tc in vectors
    ]
    results_path.write_text(json.dumps(actuals, indent=2), encoding="utf-8")

    rc_chk = conformance_cli_main(
        [
            "check-results",
            str(model_path),
            str(results_path),
            "--markdown-out",
            str(report_md),
        ]
    )
    assert rc_chk == 0
    assert "PASSED" in report_md.read_text(encoding="utf-8")

    # Wire the generated pytest scaffold to the reference implementation and execute pytest
    scaffold_src = pytest_file.read_text(encoding="utf-8")
    wired = scaffold_src.replace(
        '''    raise NotImplementedError(
        "Wire evaluate_sut(inputs) to your implementation of 'park-admission'."
    )''',
        '''    base_fee = 50.0
    admission_fee = 0.75 * base_fee if inputs["isLowSeason"] else base_fee
    if inputs["ageClass"] == "SENIOR":
        discount_rate = 0.4 if inputs["creditUnit"] == 0 else 0.25
    else:
        discount_rate = 0.0
    processing_fee = 10.0 if discount_rate > 0.0 else 0.0
    fee_after_discount = admission_fee * (1.0 - discount_rate) + processing_fee
    customer_credits = 5.0 * inputs["creditUnit"]
    credit_cost = 3.0 * inputs["creditUnit"]
    final_expense = 1.1 * ((fee_after_discount - customer_credits) + credit_cost)
    return {"isEntryAllowed": inputs["totalAdmissionFund"] >= final_expense}''',
    )
    pytest_file.write_text(wired, encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", str(pytest_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Generated pytest scaffold failed:\n{proc.stdout}\n{proc.stderr}"
