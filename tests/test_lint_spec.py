"""Tests for skills/spec-author/scripts/lint_spec.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINT_SCRIPT = ROOT / "skills" / "spec-author" / "scripts" / "lint_spec.py"


def _load_lint_module():
    spec = importlib.util.spec_from_file_location("lint_spec", LINT_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lint_spec"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_clean_ears_spec_passes() -> None:
    mod = _load_lint_module()
    md = """# Requirements: Rate Limiter

## Glossary
- **RateLimiter**: Gateway component enforcing per-client request quotas.
- **RequestCount**: Non-negative integer count of requests in the current 60-second window.

## Requirements

### Requirement 1: Request Throttling
#### Acceptance Criteria
1.1 WHEN a client request arrives and RequestCount is at most 100, THE RateLimiter SHALL forward the client request.
1.2 IF RequestCount exceeds 100, THEN THE RateLimiter SHALL return HTTP 429.
1.3 WHERE burst mode is enabled, WHILE queue depth is below 50, WHEN a client request arrives, THE RateLimiter SHALL enqueue the client request.
"""
    report = mod.lint_markdown_spec(md)
    assert report["ok"] is True
    assert report["error_count"] == 0
    assert report["warning_count"] == 0
    assert report["ac_count"] == 3


def test_buggy_refund_spec_flags_expected_issues() -> None:
    mod = _load_lint_module()
    md = (ROOT / "examples" / "buggy-refund-spec" / "requirements.md").read_text(encoding="utf-8")
    report = mod.lint_markdown_spec(md)
    rules = {issue["rule"] for issue in report["issues"]}
    assert report["ok"] is False
    assert "incose/ambiguous-pronoun" in rules
    assert "incose/vague-term" in rules
    assert "incose/escape-clause" in rules
    assert "incose/multiple-shalls" in rules
    assert "incose/negative-statement" in rules
    assert "glossary/undefined-actor" in rules


def test_invalid_clause_order_and_missing_glossary() -> None:
    mod = _load_lint_module()
    md = """# Requirements: Bad Order

### Requirement 1: Ordering
1.1 WHEN a button is pressed, WHILE the device is locked, THE Controller SHALL ignore the press.
"""
    report = mod.lint_markdown_spec(md)
    rules = {issue["rule"] for issue in report["issues"]}
    assert report["ok"] is False
    assert "glossary/missing-section" in rules
    assert "ears/invalid-clause-order" in rules
