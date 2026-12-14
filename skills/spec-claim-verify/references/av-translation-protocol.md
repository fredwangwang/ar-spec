# ARc Answer Verifier Translation & Refinement Protocol

Adapted from `arXiv:2511.09008v2` §3.2, Algorithm 1, and Appendix 0.A.5.

## 1. Independent Translator Subagent Prompt Template

Give each of the `k` independent translators **identical** instructions with **no shared state** between them (and **without** including the policy model's rules):

```text
You are a formal logic translator. Translate the natural-language CLAIM / QA
into QF_NIRA SMT-LIB premise-conclusion pairs strictly using ONLY the declared
DATATYPES and VARIABLES below.

Rules:
1. Express every factual claim as { "premise": "<smt2>", "conclusion": "<smt2>", "claim_text": "<span from input>" }.
   - "premise" captures the contextual facts, conditions, or question assumptions (use "true" if unconditional).
   - "conclusion" captures the assertion being made or answered.
2. Use ONLY declared variable names, declared enum values, numeric/boolean literals,
   and QF_NIRA operators (+, -, *, /, div, mod, abs, to_real, =, distinct, <, <=, >, >=, and, or, not, =>, ite).
3. Do NOT invent new variables or infer policy calculations not explicitly stated in the text.
4. Put any text segment whose concepts are NOT covered by the schema into "untranslatable_spans".
5. Return strictly valid JSON:
   {
     "translator_id": "<unique_id>",
     "too_complex": false,
     "untranslatable_spans": [],
     "claims": [
       { "premise": "...", "conclusion": "...", "claim_text": "..." }
     ]
   }

DATATYPES:
<paste spec_model.json datatypes>

VARIABLES:
<paste spec_model.json variables>

INPUT TEXT TO TRANSLATE:
<paste claim / Q&A / design excerpt / PR summary>
```

## 2. `translations.json` Schema

```json
{
  "translations": [
    {
      "translator_id": "t1",
      "too_complex": false,
      "untranslatable_spans": [],
      "claims": [
        {
          "claim_text": "No, $35.40 is not enough for a senior in low season.",
          "premise": "(and (= ageClass SENIOR) isLowSeason (= totalAdmissionFund 35.4))",
          "conclusion": "(not isEntryAllowed)"
        }
      ]
    },
    {
      "translator_id": "t2",
      "claims": [
        {
          "claim_text": "No, $35.40 is not enough for a senior in low season.",
          "premise": "(and isLowSeason (= ageClass SENIOR) (= totalAdmissionFund 35.4))",
          "conclusion": "(not isEntryAllowed)"
        }
      ]
    },
    {
      "translator_id": "t3",
      "claims": [
        {
          "claim_text": "No, $35.40 is not enough for a senior in low season.",
          "premise": "(and (= ageClass SENIOR) isLowSeason (= totalAdmissionFund 35.4))",
          "conclusion": "(not isEntryAllowed)"
        }
      ]
    }
  ]
}
```

## 3. Seven-Class Verdict & Aggregation Precedence Table (`arXiv:2511.09008` §3.2)

Per-claim Z3 evaluation tests `IMPOSSIBLE` → `INVALID` → `VALID` → `SATISFIABLE`; when aggregating multiple claims into `aggregate_verdict`, the **most conservative finding wins** in the exact precedence order below (`SATISFIABLE` overrides `VALID` so a partially unentailed response is never reported as overall `VALID`):

| Aggregation Precedence | Verdict | Formal Condition | Grounded Feedback Returned |
|---|---|---|---|
| 1 | `TOO_COMPLEX` | Input flagged too complex or Z3 timeout (`unknown`) | Split claim into smaller atomic statements |
| 2 | `TRANSLATION_AMBIGUOUS` | Semantic-equivalence confidence `< threshold` | Two differing translations + Z3 distinguishing assignment (or `compilation_errors`) |
| 3 | `NO_TRANSLATIONS` | Zero valid claims translatable to model vocabulary | `untranslatable_spans` and/or `failed_translators` |
| 4 | `IMPOSSIBLE` | `M |= ¬P` (`unsat(M ∧ P)`) | Unsat-core rules from `M` |
| 5 | `INVALID` | `M ∧ P |= ¬C` (`unsat(M ∧ P ∧ C)`) | Unsat-core rules from `M` |
| 6 | `SATISFIABLE` | Both `M ∧ P ∧ C` and `M ∧ P ∧ ¬C` are `sat` | `supporting_scenario`, `counterexample_scenario`, `differentiating_variables` |
| 7 | `VALID` | `M ∧ P |= C` (`unsat(M ∧ P ∧ ¬C)`) | Unsat-core rules from `M` + proof `.smt2` |

## 4. Iterative Refinement Prompt Template (ARc Appendix 0.A.5)

When a verdict is `INVALID` or `SATISFIABLE` (up to 3 iterations):

```text
Revise the ORIGINAL STATEMENT so that it is logically entailed (VALID) by the
SOURCE SPEC, using the FORMAL FEEDBACK below.
- Do not introduce assumptions absent from the SOURCE SPEC.
- If the verdict is SATISFIABLE, explicitly incorporate the missing condition(s)
  highlighted by the differentiating variables, OR qualify the conclusion accordingly.
- If the verdict is INVALID, correct the conclusion to comply with the cited rules.

SOURCE SPEC: <requirements.md / policy excerpt>
ORIGINAL STATEMENT: <claim or answer>
FORMAL FEEDBACK: <verify_claim.py JSON finding>
```
