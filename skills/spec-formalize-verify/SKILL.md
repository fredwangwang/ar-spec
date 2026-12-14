---
name: spec-formalize-verify
description: >-
  Formalizes software specifications into QF_NIRA SMT-LIB models
  (spec_model.json + model.smt2) and runs mathematically sound Z3 verification
  (consistency with unsat cores, non-vacuity/dead-rule checks, pairwise guard
  overlap & conflict detection, scoped multi-gap completeness, output
  determinism, deterministic structured-English vetting, and symbolic test-case
  generation). Use when verifying an existing rule-heavy spec/PRD (Spec-First,
  ARc PMC) or building a high-criticality verified spec from scratch
  (Model-First) in domains expressible in QF_NIRA (pricing, billing, refunds,
  permissions, compliance, state machines). Do NOT use for pure UI/CRUD,
  concurrency/distributed protocols, or collection/string algorithms requiring
  quantifiers or arrays.
---

# Spec Formalize & Verify (ARc PMC + Sound Z3 Verification)

Formalizes requirements into a typed `QF_NIRA` intermediate representation (`spec_model.json`), compiles to standard SMT-LIB2 (`model.smt2`), runs real Z3 verification checks, and supports human vetting via deterministic English rendering and symbolic test cases.

Read [spec-model-schema.md](./references/spec-model-schema.md) for the exact `spec_model.json` schema, `QF_NIRA` grammar, and modeling patterns before authoring a model.

## When to Use / When NOT to Use

- **Use when:** Rules are naturally expressed over Booleans, enums, integers, and reals (`QF_NIRA`) — e.g., pricing/discounts, tax/billing, refund policies, SLA/entitlements, RBAC/ABAC access control, loan/insurance eligibility, or finite state transitions — where silent conflicts, boundary gaps, or under-specification are costly.
- **Do NOT use when:** The specification centers on UI/UX flows, basic CRUD without branching logic, distributed/concurrent timing protocols, or arbitrary collection/graph/string manipulation (`forall`/`exists`, arrays, regexes) outside `QF_NIRA`. Forcing those into `QF_NIRA` creates lossy abstractions and false confidence.

## Running the Verification Engine

Run either the installed CLI (`ar-verify-spec`, installed via `uv tool install` / `pip install`) or the wrapper script bundled in this skill directory (`<skill-dir>` = the directory containing this `SKILL.md`, e.g., `.agents/skills/spec-formalize-verify`):

```bash
# If ar-spec is installed (recommended for copied skills):
ar-verify-spec <subcommand> ...

# Or via the bundled wrapper (auto-detects local repo src, active venv, or ar-verify-spec CLI):
python3 <skill-dir>/scripts/verify_spec.py <subcommand> ...
# (If symlinked from a local clone without a global install, prefix with: uv run --with z3-solver)
```

## Choose Your Mode

### Mode A: Spec-First (Default — ARc PMC Workflow)
Use when an existing PRD, RFC, policy document, or EARS `requirements.md` is the source of truth.

1. **Chunk & Autoformalize**:
   - For short specs (<~50 lines), formalize directly into `spec_model.json`.
   - For longer specs, split into coherent text spans (by section/feature). Formalize each span into a chunk `chunk_<n>.json`, maintaining declared datatypes/variables in context to minimize duplication.
   - Express every rule with explicit `guard` + `postcondition` (use `"guard": "true"` for ubiquitous / policy-wide invariants).
   - Tag every variable with its `role` (`input`, `event`, `pre_state`, `derived`, `output`) and a crisp NL `description` (essential for downstream `spec-claim-verify`).
   - Define `completeness_scopes` grouping rules that must collectively cover a decision domain (so Requirement 1 rules don't mask missing cases in Requirement 2).
2. **Syntax & Static Lint Self-Repair Loop**:
   ```bash
   python3 <skill-dir>/scripts/verify_spec.py lint <chunk_or_model.json>
   ```
   - Fix all `error` items (`qf-nira-violation`, `undeclared-symbol`, `z3-compile-error`) until `"ok": true`.
   - Investigate `warning` items (`unused-variable`, `unused-datatype`, `disjoint-rule-sets` — disjoint clusters often reveal un-unified synonyms!).
3. **Unify Chunks (if multi-span)**:
   ```bash
   python3 <skill-dir>/scripts/verify_spec.py unify chunk_1.json chunk_2.json -o spec_model.json
   ```
   - Review `synonym_candidates` in the output. Re-run with `--alias oldVar=canonicalVar` to merge semantically identical variables across chunks.
4. **Run Sound Z3 Verification**:
   ```bash
   python3 <skill-dir>/scripts/verify_spec.py verify spec_model.json \
     --check-determinism --smt2-out model.smt2 --markdown-out verification.md
   ```
   Inspect every finding:
   - `dead_rules`: Guard contradicts `background_axioms` — fix axiom bounds or guard condition.
   - `contradicted_rules`: Guard is reachable under `BA`, but triggers a contradiction whenever it fires — inspect `unsat_core` (often an unguarded general rule clashing with an exception rule!).
   - `conflicts`: Two rules have overlapping guards (`overlap_witness`) and incompatible postconditions (`unsat_core`) — disambiguate precedence or narrow guards.
   - `completeness_gaps`: Concrete `uncovered_inputs` where no rule in a scope fires — decide with the user what behavior applies and add missing AC(s).
   - `non_deterministic`: Same `shared_inputs` permits two distinct outputs (`outputs_a` vs `outputs_b`) — tighten under-specified postconditions.
5. **Human-in-the-Loop Vetting (ARc §3.1)**:
   ```bash
   python3 <skill-dir>/scripts/verify_spec.py render-english spec_model.json -o model_english.md
   python3 <skill-dir>/scripts/verify_spec.py gen-tests spec_model.json -o symbolic_tests.json
   ```
   - Present `verification.md`, key rules from `model_english.md` (template-rendered, zero LLM hallucination), and interesting edge-case scenarios from `symbolic_tests.json` in plain language.
   - Ask the user to confirm intended behavior for every gap, conflict, or surprising symbolic test case.
6. **Bidirectional Back-Patch**:
   - Apply confirmed fixes to **both** `spec_model.json` and the source `requirements.md` (keeping `requirement_ref` IDs aligned).
   - Re-run `verify` until `"passed": true`.

### Mode B: Model-First (Greenfield High-Criticality)
Use when starting from a rough idea and you want verified logic *before* drafting full acceptance criteria.

1. Clarify domain entities, bounds, events, and invariants with the user (3–5 targeted questions).
2. Author `spec_model.json` directly (datatypes, variables with descriptions, background axioms, rules, completeness scopes).
3. Iterate `lint` → `verify --check-determinism` → `gen-tests` until consistent, non-vacuous, conflict-free, and complete.
4. Run `render-english` to produce the exact logical view, then draft `requirements.md` using `spec-author` (EARS + Glossary) with 1:1 traceability IDs (`AC1_1` ↔ `1.1`).
5. Optionally cross-check the generated EARS statements back against `spec_model.json` using `spec-claim-verify` to ensure zero translation drift.

## Quality & Communication Rules
- Never hide real solver findings or claim "verified" when `verify` returns `"passed": false` or exits non-zero.
- Present findings to humans in plain domain language with concrete input/output scenarios; keep `spec_model.json` and `model.smt2` alongside the spec as auditable proof artifacts.
