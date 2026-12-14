#!/usr/bin/env python3
"""Reference CloudPulse billing & rate-limit implementation for spec-code-test demo.

Demonstrates how `ar-test-conformance check-results` catches subtle implementation bugs
(e.g., wrong boundary `pastDueDays > 7` instead of `>= 7`) against the vetted Z3 spec
model (`spec_model_fixed.json`) with exact unsat-core rule citations.

Usage:
    python3 examples/cloudpulse-billing/billing_engine.py vectors.json -o results.json [--buggy]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def evaluate_billing(inputs: dict[str, Any]) -> dict[str, Any]:
    """Conforming implementation matching spec_model_fixed.json."""
    ev_request = bool(inputs["ev_request"])
    ev_billing_cycle = bool(inputs["ev_billing_cycle"])
    plan = str(inputs["accountPlan"])
    past_due = int(inputs["pastDueDays"])
    trial_days = int(inputs["trialDaysRemaining"])
    annual = bool(inputs["annualBilling"])
    suspended = bool(inputs["isSuspended"])

    # Rate-limit tier & overdue notice (AC1_1 .. AC1_6)
    if ev_request:
        if past_due >= 7:
            rate_limit_tier = "THROTTLED"
            overdue_notice = True
        elif plan == "ENTERPRISE":
            rate_limit_tier = "UNLIMITED"
            overdue_notice = False
        elif trial_days > 0:
            rate_limit_tier = "TRIAL_BOOST"
            overdue_notice = False
        else:
            rate_limit_tier = "STANDARD"
            overdue_notice = False
    else:
        rate_limit_tier = "STANDARD"
        overdue_notice = False

    # Discount percentage (AC2_1 .. AC2_4)
    if ev_billing_cycle:
        if plan == "ENTERPRISE":
            discount = 25
        elif plan == "PRO" and annual:
            discount = 20
        else:
            discount = 0
    else:
        discount = 0

    # Suspension block (AC3_1 .. AC3_2)
    request_blocked = suspended

    return {
        "rateLimitTier": rate_limit_tier,
        "overdueNoticeSent": overdue_notice,
        "discountPercent": discount,
        "requestBlocked": request_blocked,
    }


def evaluate_billing_buggy(inputs: dict[str, Any]) -> dict[str, Any]:
    """Buggy implementation with a realistic off-by-one (`pastDueDays > 7` instead of `>= 7`)."""
    result = evaluate_billing(inputs)
    if bool(inputs["ev_request"]) and int(inputs["pastDueDays"]) == 7:
        # Planted off-by-one bug: forgets to throttle/notify at the exact boundary pastDueDays == 7
        plan = str(inputs["accountPlan"])
        trial_days = int(inputs["trialDaysRemaining"])
        if plan == "ENTERPRISE":
            result["rateLimitTier"] = "UNLIMITED"
        elif trial_days > 0:
            result["rateLimitTier"] = "TRIAL_BOOST"
        else:
            result["rateLimitTier"] = "STANDARD"
        result["overdueNoticeSent"] = False
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run CloudPulse billing implementation on conformance vectors.")
    parser.add_argument("vectors_file", type=Path, help="Path to conformance vectors JSON from `generate`.")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Output observations JSON path.")
    parser.add_argument("--buggy", action="store_true", help="Run the buggy implementation with an off-by-one error.")
    args = parser.parse_args(argv)

    data = json.loads(args.vectors_file.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        cases = data.get("test_cases") or data.get("cases", [])
    else:
        cases = data
    fn = evaluate_billing_buggy if args.buggy else evaluate_billing

    observations = [
        {
            "id": case["id"],
            "inputs": case["inputs"],
            "actual_outputs": fn(case["inputs"]),
        }
        for case in cases
    ]
    args.output.write_text(json.dumps(observations, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
