# Changelog

All notable changes to `ar-spec` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-13

### Added
- **Core Z3 Automated Reasoning Engine (`ar_spec`)**:
  - `QF_NIRA` S-expression parser, static/semantic linter, cross-chunk variable unifier, and native Z3 SMT-LIB2 compiler.
  - Sound 6-step specification verifier (`ar-verify-spec`): background axiom consistency, full model consistency with unsat cores, per-rule non-vacuity (dead & contradicted rules), pairwise conflict/subsumption/overlap detection (including indirect conflicts via ubiquitous invariants), scoped guard completeness with threshold-region blocking clauses, and output determinism checking.
  - Deterministic structured-English renderer (`render-english`) and symbolic test case synthesizer (`gen-tests`).
  - ARc Answer Verifier (`ar-verify-claim`, Algorithm 1): k-way redundant translation equivalence with per-translator isolated compilation, 7-class formal verdicts (`VALID`, `INVALID`, `SATISFIABLE`, `IMPOSSIBLE`, `TRANSLATION_AMBIGUOUS`, `NO_TRANSLATIONS`, `TOO_COMPLEX`), differentiating variables, and standalone `.smt2` proof export.
  - Spec-to-code conformance engine & Z3 formal oracle (`ar-test-conformance`): generates deduplicated Z3-proven conformance vectors (rule activations, guard negations, enum coverage, adaptive numeric boundaries), scaffolds `pytest` suites, and verifies real execution traces (`PASS`, `FAIL` with unsat-core rule citations + witness, `INVALID_INPUT`).
- **4 Agent Skills (`skills/`)**:
  - `spec-author` — zero-dependency EARS + INCOSE + Glossary specification linter (`lint_spec.py`).
  - `spec-formalize-verify` — Spec-First (ARc PMC) and Model-First formalization + Z3 verification skill.
  - `spec-claim-verify` — downstream natural-language claim verification skill.
  - `spec-code-test` — language-agnostic spec-to-code conformance testing and Z3 oracle skill.
- **Examples (`examples/`)**:
  - `cloudpulse-billing` — end-to-end 4-skill walkthrough from flawed PRD to verified spec, claim proofs, and code conformance oracle.
  - `buggy-refund-spec` — minimal demonstration of vacuous conflict, dead rule, completeness gap, and non-determinism in a globally `sat` spec.
  - `park-admission` — reproduction of the `arXiv:2511.09008v2` §3 benchmark.
- **CI & Tooling**:
  - GitHub Actions CI workflow (Ruff linting + pytest across Python 3.11–3.13 + CLI/example smoke tests).
