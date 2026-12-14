# Example: CloudPulse Billing & API Rate-Limit Spec (End-to-End Walkthrough)

This example demonstrates the full **4-skill** automated reasoning workflow on a realistic SaaS billing & rate-limiting specification containing **both authoring flaws and formal logic flaws**, walking all the way through back-patching, downstream claim verification, and spec-to-code conformance testing against real Python code.

## Files

| File | Stage | Purpose |
|---|---|---|
| [billing_spec_flawed.md](billing_spec_flawed.md) | Raw PRD | Initial draft with authoring flaws (missing glossary, vague terms, pronouns, escape clauses, multi-`SHALL`, bad EARS clause order) AND logical flaws. |
| [requirements_clean.md](requirements_clean.md) | After `spec-author` | Passes `lint_spec.py` (0 errors, 0 warnings), while preserving the 4 underlying logical flaws. |
| [spec_model_flawed.json](spec_model_flawed.json) | `spec-formalize-verify` (before fix) | Formal `QF_NIRA` model of `requirements_clean.md` — globally `sat`, yet Z3 catches all 4 logic bugs. |
| [spec_model_fixed.json](spec_model_fixed.json) | `spec-formalize-verify` (after fix) | Repaired formal model — passes all 6 Z3 checks + output determinism (`passed: true`). |
| [requirements_fixed.md](requirements_fixed.md) | Back-patched spec | Human-readable EARS + Glossary requirements updated 1:1 with `spec_model_fixed.json`. |
| [claim_translations.json](claim_translations.json) | `spec-claim-verify` | 3-translator (`k=3`) claim bundle testing `SATISFIABLE`, `INVALID`, and `VALID` verdicts against `spec_model_fixed.json`. |
| [billing_engine.py](billing_engine.py) | `spec-code-test` | Runnable Python implementation (conforming + `--buggy` off-by-one mode) checked directly against the Z3 formal oracle. |

## Planted Flaws Caught by Each Skill

### 1. Authoring Flaws (`spec-author` → `lint_spec.py`)
Running on [billing_spec_flawed.md](billing_spec_flawed.md) catches **3 errors + 5 warnings**:
- Missing `## Glossary` (`glossary/missing-section`)
- Compound multi-`SHALL` criterion in `1.2` (`incose/multiple-shalls`)
- Invalid EARS clause order `IF ... WHILE ...` in `2.3` (`ears/invalid-clause-order`)
- Vague terms (`quickly`, `appropriate`), escape clauses (`as appropriate`, `where possible`), and ambiguous pronoun (`it`)

### 2. Logical Flaws (`spec-formalize-verify` → `verify_spec.py`)
Even after [requirements_clean.md](requirements_clean.md) passes `lint_spec.py` with 0 issues (and its Z3 model is globally `sat`), running `verify --check-determinism` on [spec_model_flawed.json](spec_model_flawed.json) catches all 4 logical bugs:
1. **Dead rule (`AC1_5`)**: `trialDaysRemaining > 30` contradicts background axiom `BA1` (`0 <= trialDaysRemaining <= 14`).
2. **Vacuous pairwise conflict (`AC1_1` vs `AC1_2`)**: When `accountPlan = ENTERPRISE` and `pastDueDays >= 7`, `AC1_1` demands `UNLIMITED` while `AC1_2` demands `THROTTLED` (witness: `ev_request=True, accountPlan=ENTERPRISE, pastDueDays=7`).
3. **Completeness gaps (8 distinct gaps across 2 scopes)**:
   - `CS_RATE_LIMIT`: `accountPlan = PRO` with `pastDueDays < 7` has no matching rule.
   - `CS_DISCOUNT`: `FREE` and `PRO` + `annualBilling = false` have no matching discount rule.
4. **Output non-determinism**: `AC2_2` only constrains `discountPercent >= 25` (under-specified) and idle events leave outputs unconstrained.

### 3. Downstream Claim Verification (`spec-claim-verify` → `verify_claim.py`)
Verifying [claim_translations.json](claim_translations.json) against the vetted [spec_model_fixed.json](spec_model_fixed.json) yields:
- **Claim 1 (`SATISFIABLE`)**: *"When an Enterprise customer sends an API request, CloudPulse grants UNLIMITED rate-limit tier."* — Missing condition exposed via `differentiating_variables`: `pastDueDays` (`0` supports vs `7` refutes).
- **Claim 2 (`INVALID`)**: *"During a billing cycle, a PRO customer on monthly billing receives a 20% discount."* — Refuted with unsat-core citation `AC2_3` (`discountPercent = 0`).
- **Claim 3 (`VALID`)**: *"During a billing cycle, an ENTERPRISE customer receives a 25% discount."* — Proven with unsat-core citation `AC2_2` and standalone `.smt2` proof.

### 4. Spec-to-Code Conformance Testing (`spec-code-test` → `test_conformance.py`)
Generating 21 Z3-proven conformance vectors from [spec_model_fixed.json](spec_model_fixed.json) and executing [billing_engine.py](billing_engine.py):
- **Buggy implementation (`--buggy`, planted off-by-one `pastDueDays > 7` instead of `>= 7`)**: Fails **7 / 21** cases right at `pastDueDays=7`, citing the violated rule (`AC1_3` / Req 1.3) alongside the Z3 witness (`rateLimitTier=THROTTLED, overdueNoticeSent=True`).
- **Fixed implementation**: Passes **21 / 21** cases (`Overall Verdict: PASSED`).

## Run It Yourself

From the repository root:

```bash
# 1. spec-author: lint flawed PRD (exits 1 with 3 errors, 5 warnings) vs cleaned specs (exit 0)
python3 skills/spec-author/scripts/lint_spec.py examples/cloudpulse-billing/billing_spec_flawed.md
python3 skills/spec-author/scripts/lint_spec.py examples/cloudpulse-billing/requirements_clean.md
python3 skills/spec-author/scripts/lint_spec.py examples/cloudpulse-billing/requirements_fixed.md

# 2. spec-formalize-verify: catch all 4 logical flaws in spec_model_flawed.json (exits 1)
uv run --with z3-solver python3 skills/spec-formalize-verify/scripts/verify_spec.py \
  verify examples/cloudpulse-billing/spec_model_flawed.json --check-determinism

# 3. spec-formalize-verify: verify fixed model (exits 0, passed: true), render English, & generate tests
uv run --with z3-solver python3 skills/spec-formalize-verify/scripts/verify_spec.py \
  verify examples/cloudpulse-billing/spec_model_fixed.json --check-determinism
uv run --with z3-solver python3 skills/spec-formalize-verify/scripts/verify_spec.py \
  render-english examples/cloudpulse-billing/spec_model_fixed.json
uv run --with z3-solver python3 skills/spec-formalize-verify/scripts/verify_spec.py \
  gen-tests examples/cloudpulse-billing/spec_model_fixed.json --max-tests 15

# 4. spec-claim-verify: verify 3 downstream claims and export standalone Z3 .smt2 proofs
uv run --with z3-solver python3 skills/spec-claim-verify/scripts/verify_claim.py \
  examples/cloudpulse-billing/spec_model_fixed.json \
  examples/cloudpulse-billing/claim_translations.json \
  --threshold 1.0 --export-proofs /tmp/cloudpulse_proofs

# 5. spec-code-test: generate Z3 vectors and check buggy vs conforming Python implementation
uv run --with z3-solver python3 skills/spec-code-test/scripts/test_conformance.py generate \
  examples/cloudpulse-billing/spec_model_fixed.json -o /tmp/cp_vectors.json

# Buggy implementation (--buggy): Z3 oracle catches 7/21 violations at pastDueDays=7 (exits 1)
python3 examples/cloudpulse-billing/billing_engine.py /tmp/cp_vectors.json -o /tmp/cp_buggy.json --buggy
uv run --with z3-solver python3 skills/spec-code-test/scripts/test_conformance.py check-results \
  examples/cloudpulse-billing/spec_model_fixed.json /tmp/cp_buggy.json --markdown-out /tmp/cp_buggy.md

# Conforming implementation: Z3 oracle reports 21/21 PASSED (exits 0)
python3 examples/cloudpulse-billing/billing_engine.py /tmp/cp_vectors.json -o /tmp/cp_fixed.json
uv run --with z3-solver python3 skills/spec-code-test/scripts/test_conformance.py check-results \
  examples/cloudpulse-billing/spec_model_fixed.json /tmp/cp_fixed.json --markdown-out /tmp/cp_fixed.md
```
