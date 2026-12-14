# Spec-to-Code Conformance Testing Guide

## 1. Observation JSON Schema (`actual_results.json`)

`check-results` accepts either a top-level JSON array or an object containing `"results"`, `"observations"`, or `"test_cases"`:

```json
{
  "results": [
    {
      "id": "TC1",
      "inputs": {
        "ageClass": "SENIOR",
        "isLowSeason": true,
        "totalAdmissionFund": 35.4,
        "creditUnit": 3
      },
      "actual_outputs": {
        "isEntryAllowed": true
      }
    }
  ]
}
```

### Key Rules
- Every key in `inputs` and `actual_outputs` (or `outputs`) MUST match a declared variable name in `spec_model.json`.
- Value types must match `spec_model.json`:
  - `Bool` → JSON `true` / `false`
  - `Int` → JSON integer (e.g., `3`)
  - `Real` → JSON number (e.g., `35.4`); matched within `--float-tolerance` (default `1e-4`)
  - Enum datatype → exact constructor string (e.g., `"SENIOR"`)
- You may optionally include `derived` variables in `actual_outputs` (or a separate `"derived"` dict) to catch internal calculation errors even when the final boolean output happens to match!

## 2. Mode A vs. Mode B Selection

| Scenario | Recommended Mode | Why |
|---|---|---|
| Deterministic spec + Python codebase | Mode A (`--export-pytest`) | Fastest CI feedback; zero Z3 dependency needed during normal `pytest` runs |
| Deterministic spec + TS/Go/Java/Rust | Mode A (native test runner reading `conformance_tests.json`) | Native CI integration; keep `conformance_tests.json` checked into repo |
| Non-deterministic / relational spec (multiple valid outputs for same input) | Mode B (`check-results`) | Direct equality assertions falsely fail valid alternative outputs; Z3 oracle accepts any output satisfying `M ∧ inputs ∧ actual_outputs` |
| Differential / fuzz testing (hundreds of random or production inputs) | Mode B (`check-results`) | Z3 acts as an exact formal oracle for arbitrary inputs without manually writing expected outputs |

## 3. Example Native Test Adapter (TypeScript / Vitest)

```ts
import { describe, it, expect } from "vitest";
import vectors from "./conformance_tests.json";
import { evaluateParkAdmission } from "../src/pricing";

describe("park-admission spec conformance", () => {
  for (const tc of vectors.test_cases) {
    it(`${tc.id} (${tc.trigger_kind}: ${tc.target})`, () => {
      const actual = evaluateParkAdmission(tc.inputs);
      for (const [key, expected] of Object.entries(tc.outputs)) {
        if (typeof expected === "number" && !Number.isInteger(expected)) {
          expect(actual[key]).toBeCloseTo(expected, 4);
        } else {
          expect(actual[key]).toEqual(expected);
        }
      }
    });
  }
});
```

## 4. Interpreting `check-results` Failures

When a case returns `"status": "FAIL"`:
- **`violated_rules`**: Minimal unsat core from Z3 listing the exact spec rules/axioms that contradict `(inputs, actual_outputs)`, along with `requirement_ref` and natural-language `description`.
- **`expected_valid_outputs`**: A concrete output assignment that Z3 proved valid under `M ∧ inputs`, making debugging immediate.
