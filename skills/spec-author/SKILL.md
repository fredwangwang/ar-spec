---
name: spec-author
description: >-
  Drafts or normalizes software specifications into formalization-ready
  Glossary + EARS + INCOSE requirements documents before automated reasoning.
  Use when creating a new spec from rough ideas or cleaning up an ambiguous
  PRD/RFC for policy, pricing, billing, access-control, eligibility, or
  state-machine logic so formal SMT statements can be extracted without
  TranslationAmbiguous or NoTranslations failures. Do NOT use for pure UI
  layout, simple CRUD plumbing, or exploratory prototypes.
---

# Spec Author (Formalization-Ready EARS + INCOSE + Glossary)

Write specifications with the semantic precision needed for neurosymbolic formalization (`spec-formalize-verify`) while avoiding rigid IDE boilerplate.

> **Why this exists:** Unstructured natural language causes two main failure modes in automated reasoning (`arXiv:2511.09008` §5): overlapping/undefined vocabulary (`NoTranslations` / `TranslationAmbiguous`) and implicit cross-section exceptions (`IMPOSSIBLE`). A crisp **Glossary + atomic EARS + INCOSE rules** fixes both at authoring time.

## When to Use / When NOT to Use

- **Use when:** Authoring or cleaning up rule-heavy specifications (pricing/discounts, billing/tax, refunds, RBAC/ABAC permissions, eligibility/compliance, state machines) intended for formal verification or high-precision engineering handoff.
- **Do NOT use when:** Writing pure UI/visual specs, simple CRUD endpoints with no branching invariants, throwaway prototypes, or free-form architecture brainstorming where EARS ceremony adds friction without catching logic bugs.

## Workflow

### 1. Establish the Domain Glossary First
Before writing requirements, create a `## Glossary` section defining every:
- **System / Component actor** referenced in `THE <System> SHALL ...`
- **Enumerated domain / state** (explicitly list all valid enum values, e.g., `AgeClass ∈ {CHILD, ADULT, SENIOR}`)
- **Numeric quantity & unit/bounds** (e.g., `admissionFee` in USD, `>= 0`; `delayHours` in hours, `>= 0`)
- **Primary event / trigger** (note whether events are mutually exclusive per step)

Each Glossary entry maps directly to a datatype or variable in `spec_model.json`.

### 2. Rewrite Requirements into Atomic EARS Statements
Read [ears-incose-guide.md](./references/ears-incose-guide.md) when you need pattern templates or SMT mapping examples.

For every functional rule, write a numbered Acceptance Criterion (`1.1`, `1.2`, ...) conforming to **one** of the 6 EARS patterns:
1. **Ubiquitous**: `THE <System> SHALL <response>`
2. **Event-driven**: `WHEN <trigger>, THE <System> SHALL <response>`
3. **State-driven**: `WHILE <condition>, THE <System> SHALL <response>`
4. **Unwanted event**: `IF <condition>, THEN THE <System> SHALL <response>`
5. **Optional feature**: `WHERE <option>, THE <System> SHALL <response>`
6. **Complex**: `[WHERE <opt>,] [WHILE <state>,] [WHEN/IF <event>,] [THEN] THE <System> SHALL <response>` (strict clause order!)

### 3. Make Exceptions and Precedence Explicit
Never write a broad rule in Section 1 ("If the flight operated and passenger did not travel, deny refund") and an unguarded override in Section 4 ("If denied boarding, grant refund") — that creates a logical contradiction (`IMPOSSIBLE`).
- Either **guard the general rule** (`AND passenger was NOT denied boarding`), or
- Explicitly state a **precedence / exception list** in the general rule's condition.

### 4. Enforce INCOSE Precision Rules
- **No pronouns** (`it`, `they`, `them`, `their`): repeat the explicit Glossary noun.
- **No vague terms** (`quickly`, `reasonable`, `adequate`, `gracefully`, `user-friendly`): specify measurable bounds or concrete states.
- **No escape clauses** (`where possible`, `if feasible`, `as appropriate`): state the exact condition under which the behavior applies.
- **One thought per criterion**: split compound multi-`SHALL` requirements into separate numbered ACs.

### 5. Lint and Fix Before Handoff
Run the zero-dependency linter script bundled in this skill directory (`<skill-dir>` = the directory containing this `SKILL.md`, e.g., `.agents/skills/spec-author`):

```bash
python3 <skill-dir>/scripts/lint_spec.py <path/to/requirements.md>
```

- Fix all `error` diagnostics (missing Glossary, malformed EARS pattern, clause order violations, multiple `SHALL`s).
- Resolve `warning` diagnostics (pronouns, vague terms, escape clauses, undefined actors) unless an exception is genuinely justified (e.g., a safety invariant using `SHALL NOT`).
- Once clean, hand off to `spec-formalize-verify` to build and Z3-verify `spec_model.json`.
