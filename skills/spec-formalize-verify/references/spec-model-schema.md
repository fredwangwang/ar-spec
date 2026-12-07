# `spec_model.json` Schema & QF_NIRA Modeling Reference

## Logical Fragment (`QF_NIRA` — `arXiv:2511.09008` Fig. 6)

Expressions MUST stay inside quantifier-free SMT-LIB with nonlinear integer/real arithmetic and enumerated datatypes:

- **Types (`τ`)**: `Int`, `Real`, `Bool`, or any declared enum datatype name `k`.
- **Operators**: `+`, `-`, `*`, `/`, `div`, `mod`, `abs`, `to_real`, `to_int`, `is_int`, `=`, `distinct`, `<`, `<=`, `>`, `>=`, `and`, `or`, `not`, `=>`, `xor`, `ite`, `let`.
- **Literals**: integers (`0`, `65`, `(- 5)`), reals (`0.75`, `50.0`), booleans (`true`, `false`), declared enum constructors (`SENIOR`).
- **Forbidden**: `forall`, `exists`, `lambda`, strings (`"..."`), arrays (`select`/`store`), bitvectors (`bv*`), uninterpreted functions.

> **Type discipline in Z3:** Do not mix `Int` and `Real` without explicit conversion (`(to_real intVar)`). Use `Real` for money/percentages/rates and `Int` for discrete counts/steps/indices.

## JSON Schema

```json
{
  "schema_version": "1.0",
  "feature_name": "kebab-case-name",
  "source_spec": "requirements.md",
  "datatypes": [
    {
      "name": "AgeClass",
      "values": ["CHILD", "ADULT", "SENIOR"],
      "description": "Visitor age bracket"
    }
  ],
  "variables": [
    {
      "name": "ageClass",
      "type": "AgeClass",
      "role": "input",
      "description": "Age classification of the visitor"
    },
    {
      "name": "isLowSeason",
      "type": "Bool",
      "role": "input",
      "description": "Whether the admission date is in low season"
    },
    {
      "name": "admissionFee",
      "type": "Real",
      "role": "derived",
      "description": "Base seasonal admission fee before discounts"
    },
    {
      "name": "isEntryAllowed",
      "type": "Bool",
      "role": "output",
      "description": "Whether total available funds cover final post-tax expense"
    }
  ],
  "background_axioms": [
    {
      "id": "BA0",
      "kind": "domain",
      "description": "Base fee is fixed at $50",
      "expr": "(= baseFee 50.0)"
    }
  ],
  "rules": [
    {
      "id": "AC1_1",
      "requirement_ref": "1.1",
      "ears_pattern": "state-driven",
      "description": "WHILE in low season, THE PricingEngine SHALL set admission fee to 75% of base fee.",
      "guard": "isLowSeason",
      "postcondition": "(= admissionFee (* 0.75 baseFee))",
      "scope_group": "season-pricing"
    }
  ],
  "completeness_scopes": [
    {
      "id": "CS_SEASON",
      "description": "Every visit must match a seasonal pricing rule",
      "precondition": "true",
      "rule_ids": ["AC1_1", "AC1_2"]
    }
  ]
}
```

### Variable `role` Values
| Role | Used For |
|---|---|
| `input` | External parameters/facts supplied to a decision |
| `event` | Boolean action triggers (e.g., `ev_submit`, `ev_cancel`) |
| `pre_state` | System state before a transition (`state_pre`) |
| `derived` | Intermediate computed quantities (e.g., `feeAfterDiscount`) |
| `output` | Observable post-state or decision outcomes (`isEntryAllowed`, `refundDecision`) |

`completeness` blocking clauses project onto `{input, event, pre_state}`; `--check-determinism` checks uniqueness of `{output}` given fixed `{input, event, pre_state}`.

## Modeling Patterns & Pitfalls

1. **General Rule + Exception (Avoiding `IMPOSSIBLE` / Pairwise Conflicts)**
   - **Wrong:**
     - `R1`: `guard: "(and flightOperated (not didTravel))"`, `post: "(not refundEligible)"`
     - `R2`: `guard: "(= disruption DENIED_BOARDING)"`, `post: "refundEligible"`
     - When `flightOperated ∧ ¬didTravel ∧ disruption == DENIED_BOARDING`, `R1` and `R2` directly conflict!
   - **Right:** Narrow `R1`'s guard to exclude exceptions:
     `guard: "(and flightOperated (not didTravel) (not (= disruption DENIED_BOARDING)))"`.

2. **Mutual Exclusion of Primary Events**
   - For reactive specs with `ev_a`, `ev_b`, `ev_c`, add a `mutual_exclusion` background axiom:
     `(and (not (and ev_a ev_b)) (not (and ev_a ev_c)) (not (and ev_b ev_c)))`
     and if a step must always have one trigger, `(or ev_a ev_b ev_c)`.

3. **Scoped Completeness**
   - Always group rules by decision responsibility in `completeness_scopes` (e.g., `CS_PRICING`, `CS_REFUND`) rather than relying on one global scope. Otherwise, an always-covered pricing decision hides missing refund cases!

4. **Choice Variables in Optimization/Policy Models**
   - If a user can *choose* an action (e.g., `creditUnit >= 0` in the Park Admission policy), tag `creditUnit` as `input` (or `derived` if checking satisfiability across choices). When verifying "is $35.40 enough?", `creditUnit` is unconstrained by the premise, allowing Z3 to discover the winning choice `creditUnit = 3`!
