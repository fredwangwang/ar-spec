# EARS Patterns, INCOSE Rules, and SMT Mapping Guide

## The 6 EARS Patterns → QF_NIRA Mapping

Every EARS statement maps cleanly to a `RuleDef(guard, postcondition)` in `spec_model.json`:

| Pattern | Template | Formal `guard` | Formal `postcondition` |
|---|---|---|---|
| **Ubiquitous** | `THE <System> SHALL <response>` | `true` | `<response>` |
| **Event-driven** | `WHEN <trigger>, THE <System> SHALL <response>` | `<trigger>` | `<response>` |
| **State-driven** | `WHILE <state>, THE <System> SHALL <response>` | `<state>` | `<response>` |
| **Unwanted event** | `IF <fault>, THEN THE <System> SHALL <response>` | `<fault>` | `<response>` |
| **Optional feature** | `WHERE <feature>, THE <System> SHALL <response>` | `<feature>` | `<response>` |
| **Complex** | `WHERE <opt>, WHILE <state>, WHEN/IF <trigger>, [THEN] THE <System> SHALL <response>` | `(and <opt> <state> <trigger>)` | `<response>` |

### Strict Complex Clause Order
Clauses MUST appear in exact order:
`WHERE` → `WHILE` → `WHEN` / `IF` → (`THEN` if `IF` was used) → `THE <System>` → `SHALL`

## Recommended Minimal Document Structure

Unlike heavy IDE templates, only two semantic structures matter for downstream formalization:

```markdown
# Requirements: <Feature Name>

## Glossary
- **SystemActor**: Exact component responsible for enforcing rules.
- **DomainEnum**: Enumerated values `{VAL_A, VAL_B, VAL_C}`.
- **NumericVar**: Units, type (`Int`/`Real`), and valid range (e.g., `>= 0`).

## Requirements

### Requirement 1: <Short Title>
1.1 WHEN <trigger>, THE <SystemActor> SHALL <measurable response>.
1.2 IF <unwanted condition>, THEN THE <SystemActor> SHALL <error response>.
```

## INCOSE Anti-Patterns → Formalizable Rewrites

| Violation | Bad Requirement | Formalizable Rewrite |
|---|---|---|
| **Pronoun** | `WHEN a request fails, THE Gateway SHALL retry it.` | `WHEN a request fails, THE Gateway SHALL retry the failed request up to 3 times.` |
| **Vague term** | `THE API SHALL respond quickly.` | `WHEN a valid request is received, THE API SHALL return a response within 200ms.` |
| **Escape clause** | `IF storage is full, THEN THE Writer SHALL compact logs where possible.` | `IF storageUtilization >= 0.90 AND compactionEnabled is true, THEN THE Writer SHALL run log compaction.` |
| **Compound rule** | `WHEN a user logs out, THE AuthService SHALL revoke the token and SHALL clear cookies.` | Split into `1.1` (revoke token) and `1.2` (clear cookies). |
| **Implicit exception** | `1.1 IF flightOperated AND notTraveled, THEN THE RefundEngine SHALL deny refund.` + `2.1 IF deniedBoarding, THEN THE RefundEngine SHALL approve refund.` | Guard `1.1`: `IF flightOperated AND notTraveled AND disruptionReason != DENIED_BOARDING, THEN THE RefundEngine SHALL deny refund.` |
