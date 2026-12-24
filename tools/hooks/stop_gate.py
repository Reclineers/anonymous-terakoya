#!/usr/bin/env python3
"""Stop hook gate for anonymous-terakoya.

Guards against infinite loops via stop_hook_active, skips clean worktrees, and
runs the fast deterministic harness verifier before allowing completion when
files have been modified.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def has_uncommitted_changes(repo_root: Path) -> bool:
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except OSError:
        return True
    return bool(res.stdout.strip())


def run_stop_gate(payload: dict, repo_root: Path = REPO_ROOT) -> tuple[int, str]:
    """Return (exit_code, stderr_message) for a Stop hook invocation."""
    if payload.get("stop_hook_active"):
        return 0, ""
    if not has_uncommitted_changes(repo_root):
        return 0, ""

    checker = repo_root / "tools" / "check_harness.py"
    if not checker.exists():
        return 2, f"[stop_gate] ハーネス検査スクリプトが見つかりません: {checker}"

    res = subprocess.run(
        [sys.executable, str(checker), "--quiet"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip()
        return 2, f"[stop_gate] 完了前のハーネス検証が失敗しました:\n{detail}"
    return 0, ""


def main() -> int:
    raw = sys.stdin.read().strip()
    payload: dict = {}
    if raw:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {}
    code, msg = run_stop_gate(payload, REPO_ROOT)
    if msg:
        print(msg, file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
