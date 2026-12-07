#!/usr/bin/env python3
"""Zero-dependency EARS + INCOSE + Glossary linter for formalization-ready specs."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VAGUE_TERMS_RE = re.compile(
    r"\b(quickly|fast|slowly|adequate|adequately|reasonable|reasonably|"
    r"appropriate|appropriately|user-friendly|intuitive|soon|minimal|"
    r"gracefully|efficiently|properly|sufficient|sufficiently|"
    r"approximately|various|etc\.?)\b",
    re.IGNORECASE,
)

ESCAPE_CLAUSES_RE = re.compile(
    r"\b(where possible|if possible|if feasible|as appropriate|as needed|"
    r"as applicable|best effort|when practical|if practical|"
    r"to the extent possible)\b",
    re.IGNORECASE,
)

PRONOUNS_RE = re.compile(r"\b(it|its|they|them|their|theirs)\b", re.IGNORECASE)
SHALL_NOT_RE = re.compile(r"\bSHALL\s+NOT\b")
SHALL_RE = re.compile(r"\bSHALL\b")
THE_SYSTEM_SHALL_RE = re.compile(r"\bTHE\s+([A-Za-z][A-Za-z0-9_\- ]{0,40}?)\s+SHALL\b")

AC_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*)?(?:AC)?(\d+(?:\.\d+)?)\.?(?:\*\*)?[:\s]+(.+)$"
)
GLOSSARY_BULLET_RE = re.compile(
    r"^\s*[-*]\s+(?:\*\*([^*]+)\*\*|`([^`]+)`)\s*(?:[:\u2014\-(]|$)"
)
GLOSSARY_TABLE_RE = re.compile(r"^\s*\|\s*\*?\*?([A-Za-z0-9_\- ]+?)\*?\*?\s*\|")


@dataclass(frozen=True)
class SpecLintIssue:
    severity: str  # "error" | "warning"
    line: int
    rule: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "line": self.line,
            "rule": self.rule,
            "message": self.message,
        }


def _normalize_term(term: str) -> str:
    return re.sub(r"[\s_\-]+", "", term).lower()


def _extract_glossary_terms(lines: list[str]) -> tuple[bool, set[str]]:
    in_glossary = False
    found_glossary = False
    terms: set[str] = set()

    for line in lines:
        stripped = line.strip()
        if re.match(r"^##\s+Glossary\b", stripped, re.IGNORECASE):
            in_glossary = True
            found_glossary = True
            continue
        if in_glossary and re.match(r"^##\s+", stripped):
            in_glossary = False
            continue
        if not in_glossary:
            continue

        m_bullet = GLOSSARY_BULLET_RE.match(line)
        if m_bullet:
            term = m_bullet.group(1) or m_bullet.group(2)
            terms.add(_normalize_term(term))
            continue
        m_table = GLOSSARY_TABLE_RE.match(line)
        if m_table:
            candidate = m_table.group(1).strip()
            if candidate.lower() not in {"term", "name", "system/term", "variable"} and not set(candidate) <= {"-"}:
                terms.add(_normalize_term(candidate))

    return found_glossary, terms


def _check_ears_clause_order(text: str, line_no: int) -> list[SpecLintIssue]:
    issues: list[SpecLintIssue] = []

    shalls = list(SHALL_RE.finditer(text))
    if not shalls:
        issues.append(
            SpecLintIssue(
                "error",
                line_no,
                "ears/missing-shall",
                "Acceptance criterion is missing uppercase EARS keyword 'SHALL'.",
            )
        )
        return issues

    if len(shalls) > 1:
        issues.append(
            SpecLintIssue(
                "error",
                line_no,
                "incose/multiple-shalls",
                f"Found {len(shalls)} 'SHALL' keywords in one criterion; split into atomic single-thought criteria.",
            )
        )

    m_sys = THE_SYSTEM_SHALL_RE.search(text)
    if not m_sys:
        issues.append(
            SpecLintIssue(
                "error",
                line_no,
                "ears/missing-the-system-shall",
                "Expected uppercase EARS form 'THE <System> SHALL <response>'.",
            )
        )
        return issues

    prefix = text[: m_sys.start()]
    # Check clause ordering in prefix: WHERE -> WHILE -> WHEN/IF -> THEN
    clauses = [
        ("WHERE", re.search(r"\bWHERE\b", prefix)),
        ("WHILE", re.search(r"\bWHILE\b", prefix)),
        ("WHEN", re.search(r"\bWHEN\b", prefix)),
        ("IF", re.search(r"\bIF\b", prefix)),
        ("THEN", re.search(r"\bTHEN\b", prefix)),
    ]
    present = [(name, m.start()) for name, m in clauses if m is not None]

    # Validate strict order: WHERE (0) < WHILE (1) < WHEN/IF (2) < THEN (3)
    rank = {"WHERE": 0, "WHILE": 1, "WHEN": 2, "IF": 2, "THEN": 3}
    present_by_pos = sorted(present, key=lambda x: x[1])
    for i in range(len(present_by_pos) - 1):
        curr_name, _ = present_by_pos[i]
        next_name, _ = present_by_pos[i + 1]
        if rank[curr_name] > rank[next_name]:
            issues.append(
                SpecLintIssue(
                    "error",
                    line_no,
                    "ears/invalid-clause-order",
                    f"EARS clause '{curr_name}' appears before '{next_name}'; required order is WHERE -> WHILE -> WHEN/IF -> THEN -> THE -> SHALL.",
                )
            )

    has_if = any(name == "IF" for name, _ in present)
    has_then = any(name == "THEN" for name, _ in present)
    if has_if and not has_then:
        issues.append(
            SpecLintIssue(
                "warning",
                line_no,
                "ears/if-without-then",
                "Unwanted-event pattern uses 'IF' without 'THEN' before 'THE <System> SHALL'.",
            )
        )

    return issues


def lint_markdown_spec(text: str) -> dict[str, Any]:
    lines = text.splitlines()
    issues: list[SpecLintIssue] = []

    found_glossary, glossary_terms = _extract_glossary_terms(lines)
    if not found_glossary:
        issues.append(
            SpecLintIssue(
                "error",
                1,
                "glossary/missing-section",
                "Missing '## Glossary' section defining domain actors, enums, and bounded variables.",
            )
        )

    in_ac_block = False
    in_requirements_section = False
    in_code_fence = False
    ac_count = 0

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue

        if re.match(r"^#{2,4}\s+Acceptance Criteria\b", stripped, re.IGNORECASE):
            in_ac_block = True
            continue
        if re.match(r"^##\s+", stripped):
            if re.match(r"^##\s+Requirements?\b", stripped, re.IGNORECASE):
                in_requirements_section = True
                in_ac_block = True
            else:
                in_requirements_section = False
                in_ac_block = False
            continue
        if re.match(r"^#{1,4}\s+", stripped):
            if re.match(r"^###\s+Requirement\b", stripped, re.IGNORECASE) or in_requirements_section:
                in_ac_block = True
            else:
                in_ac_block = False
            continue

        m_ac = AC_LINE_RE.match(line)
        is_candidate_ac = False
        ac_body = ""
        if m_ac and (in_ac_block or SHALL_RE.search(m_ac.group(2))):
            is_candidate_ac = True
            ac_body = m_ac.group(2).strip()

        if not is_candidate_ac:
            continue

        ac_count += 1
        issues.extend(_check_ears_clause_order(ac_body, idx))

        # Check Glossary coverage of <System> actor
        m_sys = THE_SYSTEM_SHALL_RE.search(ac_body)
        if m_sys and found_glossary:
            actor = m_sys.group(1).strip()
            if _normalize_term(actor) not in glossary_terms:
                issues.append(
                    SpecLintIssue(
                        "warning",
                        idx,
                        "glossary/undefined-actor",
                        f"System actor '{actor}' in 'THE {actor} SHALL' is not defined in ## Glossary.",
                    )
                )

        # INCOSE checks
        for m in VAGUE_TERMS_RE.finditer(ac_body):
            issues.append(
                SpecLintIssue(
                    "warning",
                    idx,
                    "incose/vague-term",
                    f"Vague term '{m.group(0)}' cannot be formalized cleanly; replace with measurable criteria.",
                )
            )
        for m in ESCAPE_CLAUSES_RE.finditer(ac_body):
            issues.append(
                SpecLintIssue(
                    "warning",
                    idx,
                    "incose/escape-clause",
                    f"Escape clause '{m.group(0)}' introduces ambiguity; specify the exact guard condition.",
                )
            )
        for m in PRONOUNS_RE.finditer(ac_body):
            issues.append(
                SpecLintIssue(
                    "warning",
                    idx,
                    "incose/ambiguous-pronoun",
                    f"Ambiguous pronoun '{m.group(0)}' (causes TranslationAmbiguous); name the Glossary entity explicitly.",
                )
            )
        if SHALL_NOT_RE.search(ac_body):
            issues.append(
                SpecLintIssue(
                    "warning",
                    idx,
                    "incose/negative-statement",
                    "Negative 'SHALL NOT' detected; prefer positive response phrasing unless expressing a strict prohibition invariant.",
                )
            )

    if ac_count == 0:
        issues.append(
            SpecLintIssue(
                "error",
                1,
                "ears/no-acceptance-criteria",
                "No numbered acceptance criteria found (expected e.g. '1.1 WHEN ..., THE System SHALL ...').",
            )
        )

    errors = sum(1 for i in issues if i.severity == "error")
    warnings = sum(1 for i in issues if i.severity == "warning")
    return {
        "ok": errors == 0,
        "ac_count": ac_count,
        "glossary_terms_count": len(glossary_terms),
        "error_count": errors,
        "warning_count": warnings,
        "issues": [i.to_dict() for i in issues],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lint_spec",
        description="Lint a Markdown specification for Glossary + EARS + INCOSE formalization readiness.",
    )
    parser.add_argument("spec_md", help="Path to requirements.md / spec markdown file")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero on warnings as well as errors",
    )
    args = parser.parse_args(argv)

    path = Path(args.spec_md)
    if not path.is_file():
        print(json.dumps({"ok": False, "error": f"File not found: {path}"}, indent=2), file=sys.stderr)
        return 2

    report = lint_markdown_spec(path.read_text(encoding="utf-8"))
    print(json.dumps(report, indent=2))
    if not report["ok"]:
        return 1
    if args.strict and report["warning_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
