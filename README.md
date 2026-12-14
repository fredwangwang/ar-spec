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

## Workflow: How the 4 Skills Fit Together

```mermaid
flowchart LR
    PRD["Rough PRD / RFC"] --> S1["1. spec-author<br/>Clean EARS Spec"]
    S1 --> S2["2. spec-formalize-verify<br/>Z3 Verification"]
    S2 --> Model(["Vetted spec_model.json"])
    Model --> S3["3. spec-claim-verify<br/>Verify Docs & Q&A"]
    Model --> S4["4. spec-code-test<br/>Test Real Code"]
```

- **Default (Spec-First):** Clean up a PRD with `spec-author` → formalize & verify with `spec-formalize-verify` until `passed: true` → reuse the vetted `spec_model.json` to prove downstream docs/Q&A (`spec-claim-verify`) and test real code (`spec-code-test`).
- **Greenfield (Model-First):** Author `spec_model.json` directly in step 2, verify it with Z3, then generate readable requirements via `render-english`.
- **Feedback Loop:** Any Z3 conflict, gap, or conformance failure produces concrete counterexamples and rule citations so you can fix the spec, claim, or code directly.

## Sound Z3 Verification Checks

Naive SMT-based spec checkers commonly suffer from three mathematical pitfalls:
1. **Vacuous consistency**: running bare `(check-sat)` on `(=> guard post)` trivially passes by setting all triggers/guards to `false`.
2. **Always-`unsat` completeness**: appending `(assert (not (or AC1 AC2 ...)))` to a file where `AC1, AC2, ...` are already asserted `true` always returns `unsat` ("complete!") on every satisfiable model.
3. **Missing pairwise conflict checks**: assuming `(check-sat)` returning `sat` implies zero conflicts misses overlapping guards with incompatible postconditions.

### 1. Spec Verification (`ar-verify-spec verify`)

```mermaid
flowchart LR
    In["spec_model.json"] --> Gate["1. Lint &<br/>Consistency"]
    Gate --> Checks["2. Z3 Soundness Checks<br/>• Dead / contradicted rules<br/>• Pairwise conflicts & subsumption<br/>• Completeness gaps<br/>• Output determinism"]
    Checks --> Out["verification.md<br/>+ model.smt2"]
```

<details>
<summary>Mathematical details of all 6 Z3 checks</summary>

- **Gate 0 — Static & Z3 Lint:** Enforces `QF_NIRA` grammar, declared symbols, and Z3 type safety.
- **Checks 1–2 — Axiom & Model Consistency:** Checks `sat(BA)` and `sat(BA ∧ AllRules)` with minimal **unsat cores**.
- **Check 3 — Per-Rule Non-Vacuity:** Checks dead rules (`sat(BA ∧ G_i)`) and firing consistency (`sat(BA ∧ G_i ∧ AllRules)`).
- **Check 4 — Pairwise Interactions:** For overlapping guards (`sat(BA ∧ G_i ∧ G_j)`), detects postcondition conflicts (`unsat(BA ∧ Ubiquitous ∧ G_i ∧ G_j ∧ P_i ∧ P_j)` with concrete input witness + unsat core, including indirect conflicts via ubiquitous invariants), subsumption, and benign overlaps.
- **Check 5 — Scoped Guard Completeness:** Solves `BA ∧ UpstreamRules ∧ scope.pre ∧ ¬(∨ G_i)` with **threshold-region blocking clauses** to enumerate structurally distinct gaps (avoiding duplicate integer points like `delayHours = 0, 1, 2, 3`).
- **Check 6 — Output Determinism (`--check-determinism`):** Solves `Model(in, out) ∧ Model(in, out') ∧ out ≠ out'` to catch under-specified outputs.

</details>

### 2. Claim Verification (`ar-verify-claim`, ARc Answer Verifier)

```mermaid
flowchart LR
    In["spec_model.json<br/>+ k Translations"] --> Agree{"Translators<br/>Agree?"}
    Agree -->|"No"| Amb["TRANSLATION_AMBIGUOUS"]
    Agree -->|"Yes"| Z3["Z3 Proof Check"]
    Z3 --> V["VALID (Proven)"]
    Z3 --> I["INVALID (Violated)"]
    Z3 --> S["SATISFIABLE (Missing Info)"]
    Z3 --> M["IMPOSSIBLE (Contradicts Spec)"]
```

<details>
<summary>Formal verdict definitions (ARc Algorithm 1, 7 classes)</summary>

Given vetted model `M` and `k` independent translations of a claim `(P, C)`:
- **`VALID`** (`M ∧ P ⊨ C`): proven compliant, with supporting unsat-core rules and `.smt2` proof.
- **`INVALID`** (`M ∧ P ⊨ ¬C`): refuted, with violated rules and `.smt2` proof.
- **`SATISFIABLE`** (both `M ∧ P ∧ C` and `M ∧ P ∧ ¬C` are satisfiable): returns supporting + counterexample scenarios and `differentiating_variables` showing what condition is missing.
- **`IMPOSSIBLE`** (`M ⊨ ¬P`): premise itself contradicts the spec (unsat-core rules returned).
- **`TRANSLATION_AMBIGUOUS`**: independent translations disagree below the confidence threshold (returns Z3 distinguishing assignment).
- **`NO_TRANSLATIONS`** / **`TOO_COMPLEX`**: claim is out of model scope or exceeds complexity/timeout bounds.

</details>

### 3. Spec-to-Code Conformance Testing (`ar-test-conformance`)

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
