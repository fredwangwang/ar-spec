#!/usr/bin/env python3
"""CLI wrapper for spec-code-test skill (Z3 Conformance Test Generator & Formal Oracle)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_REPO_SRC = _REPO_ROOT / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))


def _find_cli(cli_name: str) -> str | None:
    found = shutil.which(cli_name)
    if found:
        return found
    local_bin = Path.home() / ".local" / "bin" / cli_name
    if local_bin.is_file():
        return str(local_bin)
    return None


def _fallback_exec(cli_name: str) -> int | None:
    exe = _find_cli(cli_name)
    if exe:
        return subprocess.call([exe, *sys.argv[1:]])
    venv_py = _REPO_ROOT / ".venv" / "bin" / "python"
    if _REPO_SRC.is_dir() and venv_py.is_file() and Path(sys.executable).resolve() != venv_py.resolve():
        return subprocess.call([str(venv_py), str(Path(__file__).resolve()), *sys.argv[1:]])
    return None


def _run() -> int:
    try:
        from ar_spec.cli_test_conformance import main
    except ModuleNotFoundError as exc:
        rc = _fallback_exec("ar-test-conformance")
        if rc is not None:
            return rc
        print(
            f"Error: Missing Python module '{exc.name}'.\n"
            "Install the ar-spec verification engine once to use copied skills in any project:\n"
            "  uv tool install git+https://github.com/fredwangwang/ar-spec.git\n"
            "  (or from a local clone: uv tool install .  /  pip install .)\n"
            "Alternatively, symlink skills/* from a local clone and run via 'uv run --with z3-solver'.",
            file=sys.stderr,
        )
        return 2
    return main()


if __name__ == "__main__":
    raise SystemExit(_run())
