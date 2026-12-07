"""CLI entrypoint for spec-claim-verify (ARc Answer Verifier)."""

from __future__ import annotations

import argparse
import json
import sys

from ar_spec.claim_verifier import load_candidate_translations, verify_claims
from ar_spec.schema import load_spec_model
from ar_spec.smt_compiler import ModelCompilationException


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verify_claim",
        description="ARc Answer Verifier (arXiv:2511.09008 §3.2) — Redundant Translation + 7-Way Z3 Verdict",
    )
    parser.add_argument("model_json", help="Path to vetted spec_model.json")
    parser.add_argument("translations_json", help="Path to candidate translations JSON")
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.66,
        help="Minimum semantic-equivalence confidence score (1.0 for 3/3 strict, 0.66 for 2/3 balanced; default: 0.66)",
    )
    parser.add_argument(
        "--single-pass",
        action="store_true",
        help="Allow k=1 single-pass translation (sets threshold=0.0 and emits soundness warning)",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=10000,
        help="Per-check Z3 timeout in ms (default: 10000)",
    )
    parser.add_argument(
        "--export-proofs",
        help="Optional directory to export standalone .smt2 proof obligations",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        model = load_spec_model(args.model_json)
        translations = load_candidate_translations(args.translations_json)
        threshold = 0.0 if args.single_pass else args.threshold
        result = verify_claims(
            model,
            translations,
            threshold=threshold,
            timeout_ms=args.timeout_ms,
            export_proofs_dir=args.export_proofs,
        )
        print(json.dumps(result.to_dict(), indent=2))
        return 0 if result.aggregate_verdict == "VALID" else 1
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


if __name__ == "__main__":
    raise SystemExit(main())
