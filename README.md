# Automated Reasoning for Specs (`ar-spec`) — Agent Skill Suite

[![CI](https://github.com/fredwangwang/ar-spec/actions/workflows/ci.yml/badge.svg)](https://github.com/fredwangwang/ar-spec/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB.svg)](pyproject.toml)
[![arXiv:2511.09008](https://img.shields.io/badge/arXiv-2511.09008v2-b31b1b.svg)](https://arxiv.org/abs/2511.09008)

A 4-skill neurosymbolic **Automated Reasoning** suite for software specifications, combining:
- **Formalization-ready semantic authoring** (Glossary + EARS + INCOSE) without IDE boilerplate,
- **Sound Z3-backed spec verification** eliminating vacuous consistency, broken completeness checks, and missed pairwise conflicts,
- **AWS Automated Reasoning checks (ARc, `arXiv:2511.09008v2`)** Policy Model Creator (PMC) + Answer Verifier (AV) algorithms, and
- **Spec-to-code conformance testing & Z3 formal oracle** bridging vetted formal models directly to real implementation code.

## When to Use / When NOT to Use

- **High-ROI Sweet Spot (Use):** Rule-heavy, high-stakes business/policy specs expressible in `QF_NIRA` (Booleans, enums, integers, reals) — e.g., pricing & discounts, billing/tax, refund policies, SLA/entitlements, RBAC/ABAC access control, loan/insurance underwriting, compliance rules, and finite state transitions.
- **Poor Fit (Do NOT Use):** Pure UI/UX layout, simple CRUD plumbing without branching invariants, distributed concurrency/temporal protocols, or arbitrary collection/graph/string algorithms requiring quantifiers (`forall`/`exists`), arrays, or regexes.

## Skills

| Skill | Path | Purpose |
|---|---|---|
| **`spec-author`** | [skills/spec-author/SKILL.md](skills/spec-author/SKILL.md) | Draft or normalize messy PRDs/RFCs into Glossary + atomic EARS + INCOSE specs using a zero-dep linter ([lint_spec.py](skills/spec-author/scripts/lint_spec.py)). |
| **`spec-formalize-verify`** | [skills/spec-formalize-verify/SKILL.md](skills/spec-formalize-verify/SKILL.md) | Formalize specs (Spec-First ARc PMC or Model-First) into `spec_model.json` (`QF_NIRA` IR) → `model.smt2`, run 6 sound Z3 checks, render deterministic structured English, and synthesize symbolic test cases ([verify_spec.py](skills/spec-formalize-verify/scripts/verify_spec.py)). |
| **`spec-claim-verify`** | [skills/spec-claim-verify/SKILL.md](skills/spec-claim-verify/SKILL.md) | Verify downstream natural-language claims (design docs, compliance explanations, Q&A) against a vetted `spec_model.json` via ARc Algorithm 1 redundant translation equivalence (with isolated per-translator compilation) + 7-class verdicts + proof export ([verify_claim.py](skills/spec-claim-verify/scripts/verify_claim.py)). |
| **`spec-code-test`** | [skills/spec-code-test/SKILL.md](skills/spec-code-test/SKILL.md) | Bridge a vetted `spec_model.json` to **real implementation code** in any language: generate Z3 conformance vectors (rule activations, guard negations, enum coverage, adaptive numeric boundaries), scaffold `pytest` suites, and verify actual code execution traces against the Z3 policy oracle ([test_conformance.py](skills/spec-code-test/scripts/test_conformance.py)). |

## Workflow: Skills Usage Order

```mermaid
flowchart TD
    Start["Rough PRD / RFC / Feature Idea"] --> Mode{"Starting Point?"}

    Mode -->|"Spec-First (Default)"| S1["1. spec-author<br/>Glossary + Atomic EARS + INCOSE<br/>Run lint_spec.py until 0 errors"]
    S1 --> ReqDoc["Clean requirements.md"]
    ReqDoc --> S2["2. spec-formalize-verify<br/>Autoformalize -> spec_model.json<br/>lint -> unify -> Z3 verify"]

    Mode -->|"Model-First (Greenfield Critical)"| M1["1. spec-formalize-verify<br/>Author spec_model.json directly<br/>lint -> Z3 verify until passed"]
    M1 --> M2["render-english -> spec-author<br/>Draft traceable requirements.md"]
    M2 --> Vetted

    S2 --> Vet{"Z3 Passed &<br/>Human Vetted?"}
    Vet -->|"Issues / Ambiguities Found"| Fix["Inspect verification.md,<br/>model_english.md & symbolic_tests.json<br/>Back-patch requirements.md + spec_model.json"]
    Fix --> S2
    Vet -->|"Yes (passed: true)"| Vetted["Vetted Formal Artifact<br/>spec_model.json + model.smt2"]

    Vetted --> S3["3. spec-claim-verify (NL Docs / Q&A)<br/>Check Design Docs / Policy Q&A<br/>k-way translation -> ARc Alg. 1 Z3 Verdict"]
    Downstream["Downstream Claim / Design / Q&A"] --> S3
    S3 --> ClaimRes{"Verdict?"}
    ClaimRes -->|"VALID"| Done["Proven Compliant<br/>(Rule Citations + .smt2 Proofs)"]
    ClaimRes -->|"INVALID / SATISFIABLE"| Refine["Revise Claim or Design<br/>using Unsat Core / Differentiating Vars"]
    Refine --> S3
    ClaimRes -->|"IMPOSSIBLE /<br/>NO_TRANSLATIONS /<br/>TRANSLATION_AMBIGUOUS"| ModelCheck["Clarify Claim or Update<br/>spec_model.json Schema"]
    ModelCheck --> S2

    Vetted --> S4["4. spec-code-test (Real Code)<br/>Generate Z3 Conformance Vectors + pytest / Harness<br/>Verify Actual Outputs via Z3 Formal Oracle"]
    RealCode["Implementation Code<br/>(Python / TS / Go / Java / Rust)"] --> S4
    S4 --> CodeRes{"Oracle Verdict?"}
    CodeRes -->|"PASS"| CodeDone["Code Conforms to Spec<br/>(Checked-in CI Conformance Suite)"]
    CodeRes -->|"FAIL"| CodeFix["Inspect Violated Rules (Unsat Core)<br/>& Expected Witness -> Fix Code / Adapter"]
    CodeFix --> S4
```

## Sound Z3 Verification Checks

Naive SMT-based spec checkers commonly suffer from three mathematical pitfalls:
1. **Vacuous consistency**: running bare `(check-sat)` on `(=> guard post)` trivially passes by setting all triggers/guards to `false`.
2. **Always-`unsat` completeness**: appending `(assert (not (or AC1 AC2 ...)))` to a file where `AC1, AC2, ...` are already asserted `true` is mathematically guaranteed to return `unsat` ("complete!") on every satisfiable model.
3. **Missing pairwise conflict checks**: assuming `(check-sat)` returning `sat` implies zero conflicts misses overlapping guards with incompatible postconditions.

`ar_spec` addresses all three with native Z3 Python API checks:
- **Background axiom & full model consistency** with minimal **unsat cores**,
- **Per-rule non-vacuity** (dead-rule detection `sat(BA ∧ G_i)` + firing consistency `sat(BA ∧ G_i ∧ AllRules)`),
- **Pairwise guard overlap, postcondition conflict** (`unsat(BA ∧ Ubiquitous ∧ G_i ∧ G_j ∧ P_i ∧ P_j)` with concrete input witness + unsat core, including indirect conflicts via ubiquitous invariants), and **subsumption**,
- **Scoped guard completeness** (`BA ∧ UpstreamRules ∧ scope.pre ∧ ¬(∨ G_i)`) with **threshold-region blocking clauses** to enumerate structurally distinct gaps (avoiding duplicate integer points like `delayHours = 0, 1, 2, 3`),
- **Output determinism / under-specification detection** (`Model(in, out) ∧ Model(in, out') ∧ out ≠ out'`).

### What Spec Verification Does (`verify_spec.py verify`)

```mermaid
flowchart TD
    In["spec_model.json"] --> Gate0["Gate 0: Static & Z3 Lint<br/>QF_NIRA grammar, declared symbols, Z3 types"]
    Gate0 -->|"Errors"| FailLint["Exit 2: lint_failed"]
    Gate0 -->|"OK"| C1["Check 1: Background Axiom Consistency<br/>sat(BA)"]

    C1 -->|"unsat"| Core1["Report axiom_unsat_core<br/>(Stop: domain axioms contradict)"]
    C1 -->|"sat"| C2["Check 2: Full Model Consistency<br/>sat(BA ∧ AllRules) + unsat core"]

    C2 --> C3["Check 3: Per-Rule Non-Vacuity (for each Rule i)<br/>1. sat(BA ∧ G_i) -> Dead Rules<br/>2. sat(BA ∧ G_i ∧ AllRules) -> Contradicted Rules"]
    C3 --> C4["Check 4: Pairwise Interactions (for each pair i, j)<br/>If sat(BA ∧ G_i ∧ G_j):<br/>- unsat(... ∧ P_i ∧ P_j) -> Conflict + Witness + Core<br/>- G_i ⊆ G_j ∧ P_j => P_i -> Subsumed Rule<br/>- Else -> Benign Overlap"]
    C4 --> C5["Check 5: Scoped Guard Completeness<br/>Loop sat(BA ∧ scope.pre ∧ ¬(∨ G_i))<br/>Add input-projected blocking clauses<br/>-> Enumerate Distinct Completeness Gaps"]
    C5 --> C6["Check 6: Output Determinism (--check-determinism)<br/>sat(Model(in, out) ∧ Model(in, out') ∧ out ≠ out')<br/>-> Under-Specification Counterexample"]

    C6 --> Out["Emit JSON + verification.md + model.smt2<br/>passed = true iff 0 dead, 0 contradicted,<br/>0 conflicts, 0 gaps & deterministic"]
```

### What Claim Verification Does (`verify_claim.py`, ARc Answer Verifier)

```mermaid
flowchart TD
    InC["Vetted spec_model.json (M) +<br/>k Independent Translations T_1..T_k of Claim (P, C)"] --> P1{"too_complex flag<br/>or Z3 timeout?"}
    P1 -->|"Yes"| V1["TOO_COMPLEX<br/>Split claim into atomic statements"]
    P1 -->|"No"| P2{"Zero translatable<br/>claims?"}

    P2 -->|"Yes"| V3["NO_TRANSLATIONS<br/>Return untranslatable_spans"]
    P2 -->|"No"| P3{"k-way Semantic Equivalence<br/>(ARc Alg. 1: cf >= threshold)?"}

    P3 -->|"No (cf < threshold)"| V2["TRANSLATION_AMBIGUOUS<br/>Return differing translations +<br/>Z3 distinguishing assignment"]
    P3 -->|"Yes"| P4{"Premise reachable?<br/>sat(M ∧ P)"}

    P4 -->|"unsat (M |= ¬P)"| V4["IMPOSSIBLE<br/>Return unsat-core rules"]
    P4 -->|"sat"| P5{"Conclusion consistent?<br/>sat(M ∧ P ∧ C)"}

    P5 -->|"unsat (M ∧ P |= ¬C)"| V5["INVALID<br/>Return violated rules +<br/>.smt2 proof"]
    P5 -->|"sat"| P6{"Counterexample exists?<br/>sat(M ∧ P ∧ ¬C)"}

    P6 -->|"unsat (M ∧ P |= C)"| V6["VALID<br/>Return supporting rules +<br/>.smt2 proof"]
    P6 -->|"sat (both C and ¬C possible)"| V7["SATISFIABLE<br/>Return supporting + counterexample scenarios,<br/>differentiating_variables & .smt2 witnesses"]
```

### What Spec-to-Code Conformance Testing Does (`test_conformance.py`)

`spec-code-test` closes the last mile between a verified `spec_model.json` and real implementation code (avoiding the unverified gap of checking natural-language PR summaries):

1. **`generate`**: Synthesizes deduplicated, Z3-proven conformance vectors covering positive rule activations, conditional guard negations, enum constructors, and adaptive numeric boundaries (`±1` for `Int`, `±0.01` for rates/fractions, `±0.5` for integer-valued `Real`s), and optionally exports a ready-to-wire `pytest` scaffold (`--export-pytest`).
2. **`check-results`**: Acts as a language-agnostic **Z3 formal oracle** over observed `(inputs, actual_outputs)` traces from any codebase (Python, TypeScript, Go, Java, Rust):
   - `PASS` (`sat(M ∧ inputs ∧ actual_outputs)`): provably compliant even for non-deterministic specs.
   - `FAIL` (`unsat(M ∧ inputs ∧ actual_outputs)`): pinpoints exact violated spec rules (`unsat_core` + `requirement_ref`) alongside a Z3 witness of valid expected outputs.
   - `INVALID_INPUT` (`unsat(M ∧ inputs)`): flags harness inputs that violate background axioms.

## Examples

| Example | Path | Demonstrates |
|---|---|---|
| **CloudPulse Billing & Rate-Limit** | [examples/cloudpulse-billing/README.md](examples/cloudpulse-billing/README.md) | Full end-to-end 4-skill walkthrough: flawed PRD → EARS cleanup → Z3 catches dead rule, conflict, 8 gaps, & non-determinism → fixed deterministic spec → `SATISFIABLE` / `INVALID` / `VALID` claim proofs → Python code conformance oracle (`--buggy` vs fixed). |
| **Buggy Airline Refund Spec** | [examples/buggy-refund-spec/](examples/buggy-refund-spec/) | Minimal spec showing how a globally `sat` model still hides vacuous conflict, dead rule, completeness gap, and non-determinism. |
| **Park Admission Policy (ARc §3)** | [examples/park-admission/](examples/park-admission/) | Reproduces the `arXiv:2511.09008` §3 benchmark (`creditUnit=3` → \$35.3375 ≤ \$35.40). |

## What It Catches (Example Output)

Running `ar-verify-spec verify examples/buggy-refund-spec/spec_model.json --check-determinism` on a spec whose naive SMT check is globally **`sat`** immediately exposes four hidden soundness bugs with exact Z3 witnesses:

```markdown
# Formal Verification Report: buggy-refund-spec
**Overall Verdict:** `ISSUES FOUND`

- Dead rules (unreachable guard): 1  -> `AC2_1` (< delayHours 0) blocked by `BA0`
- Pairwise conflicts: 1              -> `AC1_1` vs `AC1_2`
    witness: didFlightOperate=True, didPassengerTravel=False,
             disruptionReason=DENIED_BOARDING, delayHours=0
    minimal conflicting core: post:AC1_1, post:AC1_2
- Completeness gaps found: 2         -> Scope `CS_REFUND_DECISION`
    Gap #1: didFlightOperate=False, disruptionReason=FLIGHT_CANCELLED (region: delayHours < 5)
    Gap #2: didFlightOperate=False, disruptionReason=NONE             (region: delayHours < 5)
- Output determinism: `non_deterministic`
    Allowed Output A: isRefundEligible=True,  processingTier=EXPEDITED
    Allowed Output B: isRefundEligible=False, processingTier=STANDARD
```

And running the **Z3 conformance oracle** against an implementation with an off-by-one bug (`pastDueDays > 7` instead of `>= 7` in [examples/cloudpulse-billing/billing_engine.py](examples/cloudpulse-billing/billing_engine.py)):

```markdown
# Code Conformance Report: cloudpulse-billing-and-rate-limit
**Overall Verdict:** `FAILED` (Passed: 14 / 21, Failed: 7)

- `TC2` [FAIL]:
  - Inputs: accountPlan=ENTERPRISE, ev_request=True, pastDueDays=7, ...
  - Actual outputs:                  rateLimitTier=UNLIMITED, overdueNoticeSent=False
  - Valid expected outputs (witness): rateLimitTier=THROTTLED, overdueNoticeSent=True
  - Violated spec rules / axioms:    `AC1_3` (Req 1.3)
```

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

# 4. Generate Z3 conformance vectors + pytest scaffold & run Z3 oracle check
uv run --with z3-solver python3 skills/spec-code-test/scripts/test_conformance.py generate \
  examples/park-admission/spec_model.json -o /tmp/park_vectors.json --export-pytest /tmp/test_park_conformance.py
uv run --with z3-solver python3 skills/spec-code-test/scripts/test_conformance.py check-results \
  examples/park-admission/spec_model.json /tmp/park_vectors.json --markdown-out /tmp/conformance.md

# 5. Run full automated test suite
uv run --with z3-solver --with pytest pytest -v
```

## Installing Skills in Agent Runtimes

`spec-author` (`lint_spec.py`) is zero-dependency and works anywhere immediately. `spec-formalize-verify`, `spec-claim-verify`, and `spec-code-test` require the `ar-spec` Z3 engine.

### 1. Install the `ar-spec` Engine (Recommended)

Installing `ar-spec` exposes `ar-verify-spec`, `ar-verify-claim`, and `ar-test-conformance` globally so **copied** skills work in any project without needing a local clone:

```bash
# Install directly from GitHub via uv (recommended)
uv tool install git+https://github.com/fredwangwang/ar-spec.git

# Or from a local clone
uv tool install .
# Or into your active Python environment
pip install .
```

### 2. Install Skills into Your Agent Runtime

- **Antigravity** (project workspace):
  ```bash
  mkdir -p .agents/skills
  # Copy skills into your project (requires Step 1):
  cp -r /path/to/ar-spec/skills/* .agents/skills/

  # Or symlink from a local clone (auto-resolves local src/ar_spec; Step 1 optional if using `uv run --with z3-solver`):
  ln -s /path/to/ar-spec/skills/* .agents/skills/
  ```
- **Claude Code / Codex**:
  ```bash
  mkdir -p ~/.claude/skills   # or .agents/skills inside a project
  cp -r /path/to/ar-spec/skills/* ~/.claude/skills/
  # Or symlink: ln -s /path/to/ar-spec/skills/* ~/.claude/skills/
  ```

> **How the skill wrapper scripts work:** `scripts/verify_spec.py`, `scripts/verify_claim.py`, and `scripts/test_conformance.py` automatically resolve the engine in order: local repo `src/ar_spec` (in-repo or symlinked) → active Python environment → installed `ar-verify-spec` / `ar-verify-claim` / `ar-test-conformance` CLI (including `~/.local/bin`) → local repo `.venv`.

## References & Credits

- **AWS Automated Reasoning checks (ARc):** Bayless et al., *Formalizing Natural Language Policies with Large Language Models and SMT Solvers* ([arXiv:2511.09008v2](https://arxiv.org/abs/2511.09008)) — Policy Model Creator (PMC) and Answer Verifier (AV) Algorithm 1.
- **EARS (Easy Approach to Requirements Syntax):** Mavin et al., *Easy Approach to Requirements Syntax (EARS)*, IEEE RE 2009.
- **INCOSE Guide to Writing Requirements:** Rules for atomic, unambiguous, verifiable requirement statements.
- **Z3 Theorem Prover:** de Moura & Bjørner, [Z3Prover/z3](https://github.com/Z3Prover/z3).

## License

Released under the [MIT License](LICENSE). See [CHANGELOG.md](CHANGELOG.md) for release history.
