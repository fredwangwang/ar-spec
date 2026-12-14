"""CLI entrypoint for spec-code-test (generate vectors/pytest scaffolds & check execution traces against Z3)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ar_spec.conformance import (
    check_execution_results,
    load_observations,
    render_conformance_markdown,
    render_pytest_scaffold,
)
from ar_spec.schema import load_spec_model
from ar_spec.smt_compiler import ModelCompilationException
from ar_spec.test_generator import generate_symbolic_tests


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="test_conformance",
        description="Z3 Spec-to-Code Conformance Test Generator & Formal Oracle",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser(
        "generate",
        help="Synthesize Z3 conformance vectors (and optional pytest scaffold) from spec_model.json",
    )
    p_gen.add_argument("model_json", help="Path to vetted spec_model.json")
    p_gen.add_argument("--max-tests", type=int, default=40, help="Max conformance cases to synthesize (default: 40)")
    p_gen.add_argument(
        "--no-negations",
        action="store_true",
        help="Disable guard-negation test vectors (only emit positive rule, enum, and boundary probes)",
    )
    p_gen.add_argument("--timeout-ms", type=int, default=5000, help="Per-probe Z3 timeout in ms (default: 5000)")
    p_gen.add_argument("-o", "--out", help="Optional path to write conformance_tests.json")
    p_gen.add_argument(
        "--export-pytest",
        help="Optional path to write a ready-to-wire pytest conformance test scaffold (.py)",
    )

    p_chk = sub.add_parser(
        "check-results",
        help="Verify actual code execution results (inputs -> outputs) against spec_model.json via Z3 oracle",
    )
    p_chk.add_argument("model_json", help="Path to vetted spec_model.json")
    p_chk.add_argument(
        "results_json",
        help="Path to JSON observations produced by running real code ([{id, inputs, actual_outputs/outputs}, ...])",
    )
    p_chk.add_argument(
        "--float-tolerance",
        type=float,
        default=1e-4,
        help="Absolute tolerance when matching Real values (default: 1e-4)",
    )
    p_chk.add_argument("--timeout-ms", type=int, default=5000, help="Per-case Z3 timeout in ms (default: 5000)")
    p_chk.add_argument("--markdown-out", help="Optional path to write conformance_report.md")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "generate":
            model = load_spec_model(args.model_json)
            cases = generate_symbolic_tests(
                model,
                max_tests=args.max_tests,
                timeout_ms=args.timeout_ms,
                include_negations=not args.no_negations,
            )
            payload = {
                "feature_name": model.feature_name,
                "count": len(cases),
                "test_cases": [c.to_dict() for c in cases],
            }
            out_summary: dict[str, object] = {
                "feature_name": model.feature_name,
                "count": len(cases),
            }
            if args.out:
                out_path = Path(args.out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
                out_summary["vectors_out"] = str(out_path)
            if args.export_pytest:
                py_path = Path(args.export_pytest)
                py_path.parent.mkdir(parents=True, exist_ok=True)
                scaffold = render_pytest_scaffold(
                    model,
                    cases,
                    vectors_json_path=args.out if args.out else None,
                )
                py_path.write_text(scaffold, encoding="utf-8")
                out_summary["pytest_out"] = str(py_path)

            if args.out or args.export_pytest:
                print(json.dumps(out_summary, indent=2))
            else:
                print(json.dumps(payload, indent=2))
            return 0

        if args.command == "check-results":
            model = load_spec_model(args.model_json)
            observations = load_observations(args.results_json)
            report = check_execution_results(
                model,
                observations,
                float_tolerance=args.float_tolerance,
                timeout_ms=args.timeout_ms,
            )
            if args.markdown_out:
                md_path = Path(args.markdown_out)
                md_path.parent.mkdir(parents=True, exist_ok=True)
                md_path.write_text(render_conformance_markdown(model, report), encoding="utf-8")
            print(json.dumps(report.to_dict(), indent=2))
            return 0 if report.passed else 1

    except ModelCompilationException as exc:
        print(
            json.dumps(
                {
                    "status": "compilation_error",
                    "errors": [e.to_dict() for e in exc.errors],
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return 2
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, indent=2), file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
