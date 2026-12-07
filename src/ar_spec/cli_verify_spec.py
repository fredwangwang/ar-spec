"""CLI entrypoint for spec-formalize-verify (compile, lint, unify, verify, render-english, gen-tests)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ar_spec.english_renderer import render_model_english
from ar_spec.linter import lint_spec_model, unify_chunks
from ar_spec.schema import load_spec_model, save_spec_model
from ar_spec.smt_compiler import ModelCompilationException, render_smt2
from ar_spec.spec_verifier import render_verification_markdown, verify_spec_model
from ar_spec.test_generator import generate_symbolic_tests


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verify_spec",
        description="Automated Reasoning PMC + Z3 Specification Verifier",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_comp = sub.add_parser("compile", help="Compile spec_model.json to QF_NIRA model.smt2")
    p_comp.add_argument("model_json", help="Path to spec_model.json")
    p_comp.add_argument("-o", "--out", help="Output .smt2 path (prints to stdout if omitted)")

    p_lint = sub.add_parser("lint", help="Lint spec_model.json (QF_NIRA, unused vars, disjoint clusters, Z3 types)")
    p_lint.add_argument("model_json", help="Path to spec_model.json")
    p_lint.add_argument("--no-z3", action="store_true", help="Skip Z3 parse/type check")

    p_unify = sub.add_parser("unify", help="Merge multiple chunk spec_model.json files and detect synonym candidates")
    p_unify.add_argument("chunks", nargs="+", help="Paths to chunk spec_model.json files")
    p_unify.add_argument("-o", "--out", required=True, help="Output merged spec_model.json path")
    p_unify.add_argument("--feature-name", help="Override feature_name in merged model")
    p_unify.add_argument(
        "--alias",
        action="append",
        default=[],
        help="Explicit variable alias OLD=NEW (repeatable)",
    )
    p_unify.add_argument(
        "--synonym-threshold",
        type=float,
        default=0.55,
        help="Jaccard similarity threshold for flagging synonym candidates (default: 0.55)",
    )

    p_ver = sub.add_parser("verify", help="Run full Z3 formal verification suite on spec_model.json")
    p_ver.add_argument("model_json", help="Path to spec_model.json")
    p_ver.add_argument("--max-gaps", type=int, default=5, help="Max completeness gaps per scope (default: 5)")
    p_ver.add_argument("--check-determinism", action="store_true", help="Check output uniqueness for fixed inputs")
    p_ver.add_argument("--timeout-ms", type=int, default=10000, help="Per-check Z3 timeout in ms (default: 10000)")
    p_ver.add_argument("--markdown-out", help="Optional path to write verification.md")
    p_ver.add_argument("--smt2-out", help="Optional path to also write compiled model.smt2")

    p_eng = sub.add_parser("render-english", help="Deterministically render spec_model.json into structured English")
    p_eng.add_argument("model_json", help="Path to spec_model.json")
    p_eng.add_argument("-o", "--out", help="Output markdown path (prints to stdout if omitted)")

    p_gen = sub.add_parser("gen-tests", help="Generate symbolic test cases using Z3 for human vetting")
    p_gen.add_argument("model_json", help="Path to spec_model.json")
    p_gen.add_argument("--max-tests", type=int, default=30, help="Max scenarios to synthesize (default: 30)")
    p_gen.add_argument("--timeout-ms", type=int, default=5000, help="Per-probe Z3 timeout in ms (default: 5000)")
    p_gen.add_argument("-o", "--out", help="Output JSON path (prints to stdout if omitted)")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "compile":
            model = load_spec_model(args.model_json)
            smt2 = render_smt2(model)
            if args.out:
                out_path = Path(args.out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(smt2, encoding="utf-8")
                print(json.dumps({"status": "compiled", "out": str(out_path)}, indent=2))
            else:
                print(smt2, end="")
            return 0

        if args.command == "lint":
            model = load_spec_model(args.model_json)
            report = lint_spec_model(model, check_z3_compile=not args.no_z3)
            print(json.dumps(report.to_dict(), indent=2))
            return 0 if report.ok else 1

        if args.command == "unify":
            chunks = [load_spec_model(p) for p in args.chunks]
            aliases: dict[str, str] = {}
            for item in args.alias:
                if "=" not in item:
                    raise ValueError(f"Invalid --alias '{item}', expected OLD=NEW")
                old, new = item.split("=", 1)
                aliases[old.strip()] = new.strip()
            merged, meta = unify_chunks(
                chunks,
                feature_name=args.feature_name,
                explicit_aliases=aliases,
                synonym_threshold=args.synonym_threshold,
            )
            save_spec_model(merged, args.out)
            lint_rep = lint_spec_model(merged, check_z3_compile=True)
            print(
                json.dumps(
                    {
                        "out": args.out,
                        "merge_meta": meta,
                        "lint": lint_rep.to_dict(),
                    },
                    indent=2,
                )
            )
            return 0 if lint_rep.ok else 1

        if args.command == "verify":
            model = load_spec_model(args.model_json)
            lint_rep = lint_spec_model(model, check_z3_compile=True)
            if not lint_rep.ok:
                print(
                    json.dumps(
                        {
                            "status": "lint_failed",
                            "lint": lint_rep.to_dict(),
                        },
                        indent=2,
                    )
                )
                return 2
            report = verify_spec_model(
                model,
                max_gaps_per_scope=args.max_gaps,
                check_determinism=args.check_determinism,
                timeout_ms=args.timeout_ms,
            )
            if args.smt2_out:
                smt_path = Path(args.smt2_out)
                smt_path.parent.mkdir(parents=True, exist_ok=True)
                smt_path.write_text(render_smt2(model), encoding="utf-8")
            if args.markdown_out:
                md_path = Path(args.markdown_out)
                md_path.parent.mkdir(parents=True, exist_ok=True)
                md_path.write_text(render_verification_markdown(model, report), encoding="utf-8")
            payload = report.to_dict()
            payload["lint_warnings"] = [i.to_dict() for i in lint_rep.issues if i.severity != "error"]
            print(json.dumps(payload, indent=2))
            return 0 if report.passed else 1

        if args.command == "render-english":
            model = load_spec_model(args.model_json)
            rendered = render_model_english(model)
            if args.out:
                out_path = Path(args.out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(rendered, encoding="utf-8")
                print(json.dumps({"status": "rendered", "out": str(out_path)}, indent=2))
            else:
                print(rendered)
            return 0

        if args.command == "gen-tests":
            model = load_spec_model(args.model_json)
            cases = generate_symbolic_tests(
                model,
                max_tests=args.max_tests,
                timeout_ms=args.timeout_ms,
            )
            payload = {
                "feature_name": model.feature_name,
                "count": len(cases),
                "test_cases": [c.to_dict() for c in cases],
            }
            rendered = json.dumps(payload, indent=2)
            if args.out:
                out_path = Path(args.out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(rendered + "\n", encoding="utf-8")
                print(json.dumps({"status": "generated", "count": len(cases), "out": str(out_path)}, indent=2))
            else:
                print(rendered)
            return 0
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
