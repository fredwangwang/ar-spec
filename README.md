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

    Vetted --> S3["3. spec-claim-verify (Ongoing)<br/>Check Design Docs / PRs / Q&A / Tests<br/>k-way translation -> ARc Alg. 1 Z3 Verdict"]
    Downstream["Downstream Claim / PR / Q&A"] --> S3
    S3 --> ClaimRes{"Verdict?"}
    ClaimRes -->|"VALID"| Done["Proven Compliant<br/>(Rule Citations + .smt2 Proofs)"]
    ClaimRes -->|"INVALID / SATISFIABLE"| Refine["Revise Claim or Fix Code/Design<br/>using Unsat Core / Differentiating Vars"]
    Refine --> S3
    ClaimRes -->|"IMPOSSIBLE /<br/>NO_TRANSLATIONS /<br/>TRANSLATION_AMBIGUOUS"| ModelCheck["Clarify Claim or Update<br/>spec_model.json Schema"]
    ModelCheck --> S2
```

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

## Examples

| Example | Path | Demonstrates |
|---|---|---|
| **CloudPulse Billing & Rate-Limit** | [examples/cloudpulse-billing/README.md](examples/cloudpulse-billing/README.md) | Full end-to-end 3-skill walkthrough: flawed PRD → EARS cleanup → Z3 catches dead rule, conflict, 8 gaps, & non-determinism → fixed deterministic spec → `SATISFIABLE` / `INVALID` / `VALID` claim proofs. |
| **Buggy Airline Refund Spec** | [examples/buggy-refund-spec/](examples/buggy-refund-spec/) | Minimal spec showing how a globally `sat` model still hides vacuous conflict, dead rule, completeness gap, and non-determinism. |
| **Park Admission Policy (ARc §3)** | [examples/park-admission/](examples/park-admission/) | Reproduces the `arXiv:2511.09008` §3 benchmark (`creditUnit=3` → \$35.3375 ≤ \$35.40). |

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

`spec-author` (`lint_spec.py`) is zero-dependency and works anywhere immediately. `spec-formalize-verify` and `spec-claim-verify` require the `ar-spec` Z3 engine.

### 1. Install the `ar-spec` Engine (Recommended)

Installing `ar-spec` exposes `ar-verify-spec` and `ar-verify-claim` globally so **copied** skills work in any project without needing a local clone:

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

> **How the skill wrapper scripts work:** `scripts/verify_spec.py` and `scripts/verify_claim.py` automatically resolve the engine in order: local repo `src/ar_spec` (in-repo or symlinked) → active Python environment → installed `ar-verify-spec` / `ar-verify-claim` CLI (including `~/.local/bin`) → local repo `.venv`.
