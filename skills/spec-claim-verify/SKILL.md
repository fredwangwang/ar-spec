---
name: spec-claim-verify
description: >-
  Verifies natural-language claims, design doc statements, Q&A answers, or
  policy assertions against a vetted formal spec model (spec_model.json) using
  AWS ARc Answer Verifier (arXiv:2511.09008 §3.2): redundant k-way translation,
  SMT semantic-equivalence confidence scoring, 7-class verdicts, unsat-core
  rule citations, and witness/counterexample scenarios for iterative refinement.
  Use for checking NL docs/answers/decisions against a verified policy model.
  Do NOT use as a substitute for testing real source code (use spec-code-test
  for code conformance) or on domains outside QF_NIRA.
---

# Spec Claim Verify (ARc Answer Verifier)

Checks whether downstream natural-language statements (design decisions, policy explanations, chatbot/Q&A responses, or user scenarios) are **mathematically entailed by**, **contradict**, or **missing conditions from** a vetted `spec_model.json`.

Read [av-translation-protocol.md](./references/av-translation-protocol.md) for the independent translator prompt template, `translations.json` format, 7-class verdict table, and refinement prompt.

## When to Use / When NOT to Use

- **Use when:** Auditing natural-language claims, design doc decisions, compliance explanations, or Q&A answers against a vetted `spec_model.json`.
- **Do NOT use when:**
  - You want to verify **real implementation code** — checking an LLM summary of code leaves an unverified gap between code and summary; use `spec-code-test` to execute the real code against the Z3 oracle instead.
  - The claim falls outside the model's `QF_NIRA` vocabulary (UI layout, latency/concurrency, arbitrary collections/strings).

## Running the Claim Verifier

Run either the installed CLI (`ar-verify-claim`, installed via `uv tool install` / `pip install`) or the wrapper script bundled in this skill directory (`<skill-dir>` = the directory containing this `SKILL.md`, e.g., `.agents/skills/spec-claim-verify`):

```bash
# If ar-spec is installed (recommended for copied skills):
ar-verify-claim <spec_model.json> <translations.json> \
  [--threshold 1.0 | 0.66 | --single-pass] [--export-proofs <proofs_dir>]

# Or via the bundled wrapper (auto-detects local repo src, active venv, or ar-verify-claim CLI):
python3 <skill-dir>/scripts/verify_claim.py \
  <spec_model.json> <translations.json> [--threshold 1.0 | 0.66 | --single-pass] \
  [--export-proofs <proofs_dir>]
# (If symlinked from a local clone without a global install, prefix with: uv run --with z3-solver)
```

## Workflow

### 1. Load & Check the Vetted Model Schema
- Read `datatypes` and `variables` (including every variable's NL `description`) from `spec_model.json`.
- If `spec_model.json` has not been verified with `spec-formalize-verify`, warn the user first — ARc soundness depends directly on policy model quality (`arXiv:2511.09008` §5).

### 2. Choose Operating Strictness
Pick the strictness level matching the stakes of the check (explicitly balancing ARc Table 1's soundness vs. recall tradeoff):
- **Strict (`k=3`, `--threshold 1.0`, ARc 3/3 default)**: High-stakes security, billing, compliance, or final PR/design sign-off (>99% soundness, conservative abstention).
- **Balanced (`k=3`, `--threshold 0.66`, 2/3 majority)**: Routine design doc review, spec Q&A, or test assertion checks.
- **Fast (`k=1`, `--single-pass`)**: Rapid local exploration only (skips redundant translation check; emits a soundness warning).

### 3. Produce `k` Independent Translations
- **For `k >= 2` (Strict / Balanced):** Dispatch `k` **isolated** translation subagents (do NOT let them see each other's outputs!) using the translator prompt in [av-translation-protocol.md](./references/av-translation-protocol.md). Each translator receives ONLY:
  1. The target natural-language claim / Q&A / design excerpt, and
  2. The `datatypes` and `variables` schema (+ NL descriptions) from `spec_model.json` (do **not** pass the model's rules, to avoid anchoring translation on expected verdicts).
- Each translator outputs a list of `{premise, conclusion, claim_text}` pairs in `QF_NIRA` SMT-LIB over the declared schema, plus `untranslatable_spans` for content outside the schema vocabulary (or `too_complex: true` if unmanageably large).
- Assemble all `k` outputs into `translations.json`.

### 4. Run Z3 Semantic Equivalence & Verdict Evaluation
```bash
python3 <skill-dir>/scripts/verify_claim.py \
  spec_model.json translations.json --threshold 0.66 --export-proofs ./proofs
```
The engine executes **ARc Algorithm 1** (`cf = |{T' | T' |= (P => C) ∧ T' |/= ¬P}| / k`) with per-translator isolated compilation (a syntax/type error in one translator is recorded in `failed_translators` and degrades voting gracefully instead of crashing the run). It evaluates each claim in decision order (`TOO_COMPLEX` → `TRANSLATION_AMBIGUOUS` → `NO_TRANSLATIONS` → `IMPOSSIBLE` → `INVALID` → `VALID` → `SATISFIABLE`) and aggregates multi-claim verdicts conservatively (most conservative finding wins):
1. `TOO_COMPLEX`
2. `TRANSLATION_AMBIGUOUS` (with two differing translations + Z3 distinguishing assignment, or `compilation_errors` if a translator failed to compile)
3. `NO_TRANSLATIONS` (with `untranslatable_spans` / `failed_translators`)
4. `IMPOSSIBLE` (`M |= ¬P`, with unsat-core rules)
5. `INVALID` (`M ∧ P |= ¬C`, with unsat-core rules)
6. `SATISFIABLE` (`M ∧ P |/= C` and `M ∧ P |/= ¬C`, with supporting scenario, counterexample scenario, and `differentiating_variables`)
7. `VALID` (`M ∧ P |= C`, with unsat-core rules)

### 5. Act on the Verdict & Optional Iterative Refinement (Up to 3 Rounds)
- **`VALID`**: Report proven compliance, cite `supporting_rules` (requirement refs + descriptions), and link exported `.smt2` proof files.
- **`INVALID`**: Cite the violated `supporting_rules` from the unsat core and explain the exact contradiction; revise the claim/design/code and re-verify.
- **`SATISFIABLE`**: Show the user the `differentiating_variables` between `supporting_scenario` and `counterexample_scenario` (e.g., *"Your claim holds when `creditUnit = 0`, but fails when `creditUnit = 3`"*). Revise the claim to state the missing condition (or fix the design to handle both cases) and re-verify (ARc Fig. 4: 1–3 rounds convert most `SATISFIABLE` findings into `VALID`).
- **`IMPOSSIBLE`**: Check `supporting_rules` — either the claim's own premises are contradictory, **or** `spec_model.json` itself has conflicting rules (like an unguarded exception). If the model is at fault, fix it via `spec-formalize-verify`.
- **`TRANSLATION_AMBIGUOUS` / `NO_TRANSLATIONS`**: Inspect the `distinguishing_assignment` or `untranslatable_spans`. Usually signals either an ambiguous claim (clarify pronouns/terms) or missing/overlapping variables in `spec_model.json` (update the model schema via `spec-formalize-verify`).
