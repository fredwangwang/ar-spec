---
name: spec-code-test
description: >-
  Bridges a vetted formal specification (spec_model.json) to real implementation
  code by synthesizing Z3-verified conformance test vectors (rule activations,
  guard negations, enum coverage, adaptive numeric boundaries), scaffolding
  runnable unit tests (pytest or target-language harnesses), and checking actual
  code execution outputs directly against the Z3 policy oracle with unsat-core
  rule citations. Use when verifying that real source code conforms to a formal
  policy/business-rule spec. Do NOT use for pure UI layout, trivial CRUD without
  branching rules, or async/concurrency protocols outside QF_NIRA.
---

# Spec Code Test (Z3 Spec-to-Code Conformance & Formal Oracle)

Closes the last mile between a verified `spec_model.json` and **real executable code** (in Python, TypeScript, Go, Java, Rust, etc.) — testing actual implementation behavior rather than natural-language PR summaries.

Read [conformance-test-guide.md](./references/conformance-test-guide.md) for observation JSON schemas, adapter patterns across languages, and handling non-deterministic specs.

## When to Use / When NOT to Use

- **Use when:** You have a vetted `spec_model.json` (passed `spec-formalize-verify`) for a deterministic or policy-constrained module (pricing, discounts, tax, refunds, entitlements, RBAC/ABAC, eligibility, state transitions) and want mathematically grounded test vectors + Z3 oracle verification against real code.
- **Do NOT use when:** The target code is pure UI/CSS layout, straightforward CRUD plumbing without branching rules, distributed concurrency/timing logic, or collection/string algorithms that cannot be faithfully represented in `QF_NIRA`.

## Running the Conformance Engine

Run either the installed CLI (`ar-test-conformance`) or the bundled wrapper script (`<skill-dir>` = the directory containing this `SKILL.md`, e.g., `.agents/skills/spec-code-test`):

```bash
# If ar-spec is installed globally (recommended for copied skills):
ar-test-conformance <subcommand> ...

# Or via the bundled wrapper (auto-detects local repo src, active venv, or ar-test-conformance CLI):
python3 <skill-dir>/scripts/test_conformance.py <subcommand> ...
# (If symlinked from a local clone without a global install, prefix with: uv run --with z3-solver)
```

## Workflow

### 1. Confirm `spec_model.json` Is Vetted
- Check that `spec_model.json` has passed `spec-formalize-verify` (`verify --check-determinism`).
- Note whether the spec is **deterministic** (unique output per input) or **non-deterministic / relational** (multiple valid outputs allowed per input — prefer **Mode B: Z3 Oracle** below so valid alternative outputs are never falsely failed!).

### 2. Synthesize Z3 Conformance Test Vectors
```bash
python3 <skill-dir>/scripts/test_conformance.py generate spec_model.json \
  --max-tests 40 -o conformance_tests.json \
  --export-pytest tests/test_spec_conformance.py   # optional, for Python projects
```
This produces deduplicated, Z3-proven scenarios covering:
1. Every rule firing positively (`rule_activation`)
2. Every conditional rule's negated guard branch (`rule_negation`, disable with `--no-negations`)
3. Every enum constructor of every input datatype (`enum_coverage`)
4. Adaptive numeric boundary probes (`numeric_boundary`: `±1` for `Int`, `±0.01` for rates/fractions, `±0.5` for integer-valued `Real`s)

### 3. Execute Real Code Against the Vectors

Choose the mode matching your stack and spec determinism:

#### Mode A: Direct Unit Test Suite (Deterministic Specs)
- **Python (`pytest`):** Wire `evaluate_sut(inputs)` in the generated `test_spec_conformance.py` to call your real module/function, mapping schema enum/field names to domain types, and run `pytest`.
- **TypeScript / Go / Java / Rust:** Write a thin parametrized test file in the project's native test runner (Jest/Vitest, `go test`, JUnit, `cargo test`) that loads `conformance_tests.json`, invokes the real implementation on each `case.inputs`, and asserts `case.outputs` (with float tolerance `1e-4` for `Real` fields).

#### Mode B: Language-Agnostic Z3 Oracle Verification (Any Stack, Required for Non-Deterministic / Fuzz Runs)
1. Run a tiny harness in the target language over `conformance_tests.json` inputs (and optionally additional random/fuzz/production edge inputs!) and write the observed outputs to `actual_results.json`:
   ```json
   [
     {
       "id": "TC1",
       "inputs": { "ageClass": "SENIOR", "isLowSeason": true, "totalAdmissionFund": 35.4, "creditUnit": 3 },
       "actual_outputs": { "isEntryAllowed": true }
     }
   ]
   ```
2. Check every observation against the formal Z3 oracle:
   ```bash
   python3 <skill-dir>/scripts/test_conformance.py check-results \
     spec_model.json actual_results.json \
     --float-tolerance 1e-4 --markdown-out conformance_report.md
   ```
   - `PASS`: `sat(M ∧ inputs ∧ actual_outputs)` — implementation output is provably permitted by the spec.
   - `FAIL`: `unsat(M ∧ inputs ∧ actual_outputs)` — returns `violated_rules` (exact unsat core with `requirement_ref` and rule description) plus `expected_valid_outputs` (a concrete Z3 witness of what the spec actually requires).
   - `INVALID_INPUT`: `unsat(M ∧ inputs)` — the test input itself violated background axioms (fix the harness input generator).

### 4. Diagnose Failures & Close the Loop
For every failing test case:
1. Inspect `violated_rules`, `inputs`, `actual_outputs`, and `expected_valid_outputs`.
2. Determine whether the bug is in:
   - **Implementation code** (most common: wrong boundary `>` vs `>=`, missing exception precedence, rounding/tax order bug) → fix the code and re-run tests until 100% pass.
   - **Adapter mapping** (wrong field/enum conversion or unit scaling like cents vs dollars) → fix the adapter and re-run.
   - **Specification model** (rare, if the vetted spec missed a legitimate requirement) → update `requirements.md` + `spec_model.json` via `spec-formalize-verify`, then regenerate vectors.

## Quality Rules
- Never silently weaken assertions or exclude failing conformance cases to force a green build.
- Keep `conformance_tests.json` (and the wired test file) in the repository alongside `spec_model.json` so CI re-checks spec-to-code conformance on every future PR.
