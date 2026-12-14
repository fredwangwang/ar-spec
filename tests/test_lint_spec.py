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


def test_requirements_subsection_catches_missing_shall_and_backtick_glossary() -> None:
    mod = _load_lint_module()
    md = """# Spec: Billing

## Glossary
- `BillingEngine`: Handles invoices and quotas.

## Requirements

### 1. Quotas
1.1 When a request arrives, the BillingEngine will allow it.
1.2 WHEN a request arrives, THE BillingEngine SHALL return HTTP 200.

## Constraints
- 1. Not a requirement.
"""
    report = mod.lint_markdown_spec(md)
    rules = {issue["rule"] for issue in report["issues"]}
    assert report["ok"] is False
    assert report["ac_count"] == 2
    assert "ears/missing-shall" in rules
    assert "glossary/undefined-actor" not in rules


def test_copied_skill_wrappers_delegate_or_emit_actionable_error(tmp_path: Path) -> None:
    import shutil
    import stat
    import subprocess

    for skill_name, script_name, cli_name in [
        ("spec-formalize-verify", "verify_spec.py", "ar-verify-spec"),
        ("spec-claim-verify", "verify_claim.py", "ar-verify-claim"),
        ("spec-code-test", "test_conformance.py", "ar-test-conformance"),
    ]:
        src_script = ROOT / "skills" / skill_name / "scripts" / script_name
        copied = tmp_path / ".agents" / "skills" / skill_name / "scripts" / script_name
        copied.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_script, copied)

        # 1. Without ar_spec in PYTHONPATH and without CLI on PATH/HOME -> helpful error (rc=2)
        empty_home = tmp_path / "empty_home"
        empty_home.mkdir(exist_ok=True)
        env_missing = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(empty_home),
        }
        proc_missing = subprocess.run(
            ["/usr/bin/python3", str(copied), "--help"],
            env=env_missing,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_missing.returncode == 2
        assert "uv tool install" in proc_missing.stderr
        assert "Traceback" not in proc_missing.stderr

        # 2. With CLI available in ~/.local/bin -> delegates cleanly even with minimal PATH
        fake_home = tmp_path / f"home_{skill_name}"
        fake_bin = fake_home / ".local" / "bin"
        fake_bin.mkdir(parents=True, exist_ok=True)
        stub = fake_bin / cli_name
        stub.write_text("#!/bin/sh\necho DELEGATED:$@\nexit 0\n", encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)

        env_delegated = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(fake_home),
        }
        proc_ok = subprocess.run(
            ["/usr/bin/python3", str(copied), "lint", "model.json"],
            env=env_delegated,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_ok.returncode == 0
        assert "DELEGATED:lint model.json" in proc_ok.stdout
