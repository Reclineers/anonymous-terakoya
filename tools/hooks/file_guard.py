#!/usr/bin/env python3
"""PreToolUse Edit/Write/MultiEdit guard for anonymous-terakoya.

Blocks writes outside the repository, secret/key files, public-safety leaks
(tokens, API keys, private key blocks, local home paths), and harness edits
when HARNESS_LOCK=1.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2].resolve()
STOP_NOTE = "代替手段を探さず停止し、ユーザーに確認すること。"

HARNESS_LOCKED_PATHS = (
    ".claude/",
    ".githooks/",
    ".github/workflows/",
    "tools/hooks/",
    "tools/check_harness.py",
    "AGENTS.md",
    "CLAUDE.md",
    "REVIEW.md",
)

SECRET_PATH_PATTERNS = (
    re.compile(r"(?:^|/)\.env(?:\.(?!example\b)[\w.-]+)?$"),
    re.compile(r"(?:^|/)(?:id_rsa|id_ed25519|credentials\.json|\.netrc)$"),
    re.compile(r"\.(?:pem|key|p12)$"),
)

CONTENT_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GitHub トークン", re.compile(r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    (
        "API キーまたはトークン",
        re.compile(
            r"(?<![A-Za-z0-9_-])(?:sk-(?:proj-)?[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{35}|AKIA[0-9A-Z]{16}|xox[baprs]-[0-9A-Za-z-]{10,})"
        ),
    ),
    ("秘密鍵ブロック", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----")),
    (
        "端末固有パス",
        re.compile(r"(?<![A-Za-z0-9_.-])(?:/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/|C:\\Users\\[A-Za-z0-9._-]+\\)"),
    ),
)


def scan_public_content(content: str) -> str | None:
    """Return a leak label if content contains credentials or local paths, else None."""
    if not content:
        return None
    for label, pattern in CONTENT_LEAK_PATTERNS:
        if pattern.search(content):
            return label
    return None


def extract_edit_contents(tool_input: dict) -> list[str]:
    """Collect candidate written text from Write, Edit, or MultiEdit payloads."""
    texts: list[str] = []
    for key in ("content", "new_string"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            texts.append(val)
    edits = tool_input.get("edits")
    if isinstance(edits, list):
        for item in edits:
            if isinstance(item, dict):
                val = item.get("new_string")
                if isinstance(val, str) and val:
                    texts.append(val)
    return texts


def evaluate_file_edit(
    file_path: str,
    cwd: Path | None = None,
    repo_root: Path | None = None,
    env: dict[str, str] | None = None,
    contents: list[str] | None = None,
) -> str | None:
    """Return a block reason string if editing file_path must be blocked, else None."""
    root = (repo_root or REPO_ROOT).resolve()
    base = (cwd or root).resolve()
    effective_env = env if env is not None else dict(os.environ)

    if not file_path:
        return "対象ファイルパスが空のため書き込みを遮断しました。"

    raw_path = Path(file_path)
    resolved = (raw_path if raw_path.is_absolute() else (base / raw_path)).resolve()

    try:
        rel = resolved.relative_to(root).as_posix()
    except ValueError:
        return f"リポジトリ外パス（`{file_path}`）への書き込みは禁止されています。"

    for pattern in SECRET_PATH_PATTERNS:
        if pattern.search(rel):
            return f"秘密情報・鍵ファイル（`{rel}`）への直接書き込みは禁止されています。"

    if effective_env.get("HARNESS_LOCK") == "1":
        for locked in HARNESS_LOCKED_PATHS:
            if (locked.endswith("/") and rel.startswith(locked)) or rel == locked:
                return f"`HARNESS_LOCK=1` のためハーネス設定（`{rel}`）は変更できません。"

    for text in contents or ():
        leak = scan_public_content(text)
        if leak:
            return f"公開リポジトリへの書き込み内容に{leak}の混入を検出しました（`{rel}`）。"

    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file-path", help="Inspect an explicit file path instead of Claude hook stdin JSON.")
    parser.add_argument("--content", default=None, help="Optional content string to scan alongside --file-path.")
    parser.add_argument("--cwd", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.file_path is not None:
        file_path = args.file_path
        cwd = args.cwd or REPO_ROOT
        contents = [args.content] if args.content is not None else []
    else:
        raw = sys.stdin.read()
        if not raw.strip():
            print(f"[file_guard] 入力 JSON が空のため遮断しました。{STOP_NOTE}", file=sys.stderr)
            return 2
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"[file_guard] 入力 JSON の解析に失敗したため遮断しました: {exc}。{STOP_NOTE}", file=sys.stderr)
            return 2
        tool_input = payload.get("tool_input") or {}
        file_path = tool_input.get("file_path") or tool_input.get("path") or ""
        cwd = Path(payload["cwd"]) if payload.get("cwd") else REPO_ROOT
        contents = extract_edit_contents(tool_input)

    reason = evaluate_file_edit(file_path, cwd=cwd, contents=contents)
    if reason:
        print(f"[file_guard] ブロック: {reason} {STOP_NOTE}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
