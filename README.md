# Automated Reasoning for Specs — Agent Skill Suite

A 3-skill neurosymbolic **Automated Reasoning** suite for software specifications, combining:
- **Formalization-ready semantic authoring** (Glossary + EARS + INCOSE) without IDE boilerplate,
- **Sound Z3-backed spec verification** eliminating vacuous consistency, broken completeness checks, and missed pairwise conflicts, and
- **AWS Automated Reasoning checks (ARc, `arXiv:2511.09008v2`)** Policy Model Creator (PMC) + Answer Verifier (AV) algorithms.

## Skills

| Skill | Path | Purpose |
|---|---|---|
| **`spec-author`** | [skills/spec-author/SKILL.md](skills/spec-author/SKILL.md) | Draft or normalize messy PRDs/RFCs into Glossary + atomic EARS + INCOSE specs using a zero-dep linter ([lint_spec.py](skills/spec-author/scripts/lint_spec.py)). |
| **`spec-formalize-verify`** | [skills/spec-formalize-verify/SKILL.md](skills/spec-formalize-verify/SKILL.md) | Formalize specs (Spec-First ARc PMC or Model-First) into `spec_model.json` (`QF_NIRA` IR) → `model.smt2`, run 6 sound Z3 checks, render deterministic structured English, and synthesize symbolic test cases ([verify_spec.py](skills/spec-formalize-verify/scripts/verify_spec.py)). |
| **`spec-claim-verify`** | [skills/spec-claim-verify/SKILL.md](skills/spec-claim-verify/SKILL.md) | Verify downstream claims (design docs, PR/code summaries, Q&A, tests) against a vetted `spec_model.json` via ARc Algorithm 1 redundant translation equivalence + 7-class precedence verdicts + proof export ([verify_claim.py](skills/spec-claim-verify/scripts/verify_claim.py)). |

## Sound Z3 Verification Checks

Naive SMT-based spec checkers commonly suffer from three mathematical pitfalls:
1. **Vacuous consistency**: running bare `(check-sat)` on `(=> guard post)` trivially passes by setting all triggers/guards to `false`.
2. **Always-`unsat` completeness**: appending `(assert (not (or AC1 AC2 ...)))` to a file where `AC1, AC2, ...` are already asserted `true` is mathematically guaranteed to return `unsat` ("complete!") on every satisfiable model.
3. **Missing pairwise conflict checks**: assuming `(check-sat)` returning `sat` implies zero conflicts misses overlapping guards with incompatible postconditions.

`ar_spec` addresses all three with native Z3 Python API checks:
- **Background axiom & full model consistency** with minimal **unsat cores**,
- **Per-rule non-vacuity** (dead-rule detection `sat(BA ∧ G_i)` + firing consistency `sat(BA ∧ G_i ∧ AllRules)`),
- **Pairwise guard overlap, postcondition conflict** (`unsat(BA ∧ G_i ∧ G_j ∧ P_i ∧ P_j)` with concrete input witness + unsat core), and **subsumption**,
- **Scoped guard completeness** (`BA ∧ scope.pre ∧ ¬(∨ G_i)`) with **input-projected blocking clauses** to enumerate multiple distinct gaps,
- **Output determinism / under-specification detection** (`Model(in, out) ∧ Model(in, out') ∧ out ≠ out'`).

## Quickstart

Requires Python 3.11+ and `uv` (or `z3-solver` installed in Python):

```bash
# 1. Lint an EARS/INCOSE spec (zero dependencies)
python3 skills/spec-author/scripts/lint_spec.py examples/buggy-refund-spec/requirements.md

# 2. Lint and formally verify a buggy spec (catches vacuous conflict, dead rule, gap, non-determinism)
uv run --with z3-solver python3 skills/spec-formalize-verify/scripts/verify_spec.py lint examples/buggy-refund-spec/spec_model.json
uv run --with z3-solver python3 skills/spec-formalize-verify/scripts/verify_spec.py verify examples/buggy-refund-spec/spec_model.json --check-determinism

# 3. Reproduce the arXiv:2511.09008 §3 Park Admission benchmark (creditUnit=3 -> $35.3375 <= $35.40)
uv run --with z3-solver python3 skills/spec-formalize-verify/scripts/verify_spec.py verify examples/park-admission/spec_model.json --check-determinism
uv run --with z3-solver python3 skills/spec-formalize-verify/scripts/verify_spec.py render-english examples/park-admission/spec_model.json
uv run --with z3-solver python3 skills/spec-formalize-verify/scripts/verify_spec.py gen-tests examples/park-admission/spec_model.json
uv run --with z3-solver python3 skills/spec-claim-verify/scripts/verify_claim.py \
  examples/park-admission/spec_model.json \
  examples/park-admission/translations_senior_35_40.json \
  --threshold 1.0 --export-proofs /tmp/park_proofs

# 4. Run full automated test suite
uv run --with z3-solver --with pytest pytest -v
```

## Installing Skills in Agent Runtimes

- **Antigravity**: Copy or symlink `skills/*` into `.agents/skills/` (or register paths in `.agents/skills.json`).
- **Claude Code / Codex**: Copy or symlink `skills/*` into `~/.claude/skills/` or `.agents/skills/`.
