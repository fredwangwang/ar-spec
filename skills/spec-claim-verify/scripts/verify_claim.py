#!/usr/bin/env python3
"""CLI wrapper for spec-claim-verify skill (ARc Answer Verifier)."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_SRC = Path(__file__).resolve().parents[3] / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from ar_spec.cli_verify_claim import main

if __name__ == "__main__":
    raise SystemExit(main())
