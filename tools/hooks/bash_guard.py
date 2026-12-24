#!/usr/bin/env python3
"""PreToolUse Bash guard for anonymous-terakoya.

Blocks destructive git/filesystem commands, direct pushes to develop/main,
verification bypasses, and secret/key file access.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PROTECTED_BRANCHES = frozenset({"develop", "main"})
STOP_NOTE = "代替手段を探さず停止し、ユーザーに確認すること。"

SECRET_FILE_PATTERNS = (
    re.compile(r"(?:^|/)\.env(?:\.(?!example\b)[\w.-]+)?$"),
    re.compile(r"(?:^|/)(?:id_rsa|id_ed25519|credentials\.json|\.netrc)$"),
    re.compile(r"\.(?:pem|key|p12)$"),
)

GIT_OPTS_WITH_VALUE = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix"})


def split_shell_segments(command: str) -> list[str]:
    """Split a shell command on unquoted &&, ||, ;, |, and newlines."""
    segments: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    escaped = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and quote != "'":
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if quote is not None:
            buf.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if command[i : i + 2] in ("&&", "||"):
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 2
            continue
        if ch in (";", "|", "\n"):
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)
    return segments


def tokenize_segment(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def unwrap_commands(command: str, depth: int = 0) -> list[list[str]]:
    """Expand compound commands and wrapper shells (bash -c, sh -c, env, sudo)."""
    if depth > 4:
        return [tokenize_segment(command)]
    results: list[list[str]] = []
    for seg in split_shell_segments(command):
        tokens = tokenize_segment(seg)
        if not tokens:
            continue
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tok):
                if tok == "HUSKY=0":
                    results.append([tok])
                idx += 1
                continue
            base = Path(tok).name
            if base in ("env", "command", "nohup"):
                idx += 1
                continue
            if base == "sudo":
                idx += 1
                while idx < len(tokens) and tokens[idx].startswith("-"):
                    idx += 1
                continue
            if base == "timeout" and idx + 1 < len(tokens):
                idx += 2
                continue
            break
        sub = tokens[idx:]
        if not sub:
            continue
        head = Path(sub[0]).name
        if head in ("bash", "sh", "zsh", "dash"):
            c_idx = None
            for i, arg in enumerate(sub[1:], start=1):
                if arg == "-c" or (arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:]):
                    c_idx = i
                    break
            if c_idx is not None and c_idx + 1 < len(sub):
                results.extend(unwrap_commands(sub[c_idx + 1], depth + 1))
                continue
        results.append(sub)
    return results


def current_git_branch(cwd: Path) -> str | None:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except OSError:
        return None
    if res.returncode != 0:
        return None
    return res.stdout.strip() or None


def parse_git_subcommand(tokens: list[str], cwd: Path) -> tuple[str | None, list[str], Path]:
    """Extract git subcommand, its args, and effective -C directory."""
    effective_cwd = cwd
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        if tok == "-C" and i + 1 < len(tokens):
            target = Path(tokens[i + 1])
            effective_cwd = target if target.is_absolute() else (effective_cwd / target)
            i += 2
            continue
        if tok in GIT_OPTS_WITH_VALUE:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        return tok, tokens[i + 1 :], effective_cwd
    return None, [], effective_cwd


def check_git_command(
    tokens: list[str], cwd: Path, env: dict[str, str], branch_override: str | None = None
) -> str | None:
    subcmd, args, effective_cwd = parse_git_subcommand(tokens, cwd)
    if not subcmd:
        return None
    if "--no-verify" in args and subcmd in ("commit", "push", "merge"):
        return f"`git {subcmd} --no-verify` による検証回避は禁止されています。"
    if subcmd == "commit" and any(a == "-n" for a in args):
        return "`git commit -n`（--no-verify）による検証回避は禁止されています。"
    if subcmd == "reset" and "--hard" in args:
        return "`git reset --hard` は未保存の変更を失うため禁止されています。"
    if (
        subcmd == "clean"
        and (
            any(a.startswith("-") and "f" in a[1:] for a in args if not a.startswith("--"))
            or "--force" in args
        )
    ):
        return "`git clean -f` は未追跡ファイルを削除するため禁止されています。"
    if subcmd == "checkout" and "--" in args and "." in args[args.index("--") + 1 :]:
        return "`git checkout -- .` は作業ツリー全体を上書きするため禁止されています。"
    if subcmd == "restore" and "." in args:
        return "`git restore .` は作業ツリー全体を上書きするため禁止されています。"
    if subcmd == "branch":
        has_delete = any(a in ("-D", "-d", "--delete") for a in args)
        if has_delete and any(a in PROTECTED_BRANCHES for a in args):
            return "保護ブランチ（develop / main）の削除は禁止されています。"
    if subcmd == "push":
        if any(
            a in ("-f", "--force", "--force-with-lease", "--mirror") or a.startswith("--force-with-lease=")
            for a in args
        ):
            return "`git push --force` / `--mirror` による履歴書き換えは禁止されています。"
        if any(a in ("--delete", "-d") for a in args) and any(a in PROTECTED_BRANCHES for a in args):
            return "保護ブランチ（develop / main）のリモート削除は禁止されています。"
        if env.get("ALLOW_PROTECTED_PUSH") == "1":
            return None
        positionals = [a for a in args if not a.startswith("-")]
        for ref in positionals[1:]:
            dest = ref.split(":", 1)[-1].removeprefix("refs/heads/")
            if dest in PROTECTED_BRANCHES:
                return f"保護ブランチ（{dest}）への直接 push は禁止されています（PR 経由で反映する）。"
        if len(positionals) <= 1:
            branch = branch_override if branch_override is not None else current_git_branch(effective_cwd)
            if branch in PROTECTED_BRANCHES:
                return f"現在 `{branch}` ブランチ上のため、直接 `git push` は禁止されています（作業ブランチから PR を作成する）。"
    return None


def check_rm_command(tokens: list[str]) -> str | None:
    flags = [t for t in tokens[1:] if t.startswith("-")]
    targets = [t for t in tokens[1:] if not t.startswith("-")]
    recursive = any(
        t == "--recursive" or (not t.startswith("--") and ("r" in t[1:] or "R" in t[1:])) for t in flags
    )
    if not recursive:
        return None
    for target in targets:
        norm = target.rstrip("/") or "/"
        if norm in ("/", "~", ".", "..", "*", ".git") or norm.endswith("/.git"):
            return f"`rm` による広範囲または `.git` の再帰削除（`{target}`）は禁止されています。"
    return None


def check_secret_access(tokens: list[str]) -> str | None:
    for tok in tokens[1:]:
        if tok.startswith("-"):
            continue
        cleaned = tok.strip("'\"")
        for pattern in SECRET_FILE_PATTERNS:
            if pattern.search(cleaned):
                return f"秘密情報・鍵ファイル（`{cleaned}`）へのアクセスは禁止されています。"
    return None


def evaluate_command(
    command: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    branch_override: str | None = None,
) -> str | None:
    """Return a block reason string if command must be blocked, else None."""
    effective_cwd = cwd or REPO_ROOT
    effective_env = env if env is not None else dict(os.environ)
    for tokens in unwrap_commands(command):
        if not tokens:
            continue
        if tokens[0] == "HUSKY=0":
            return "`HUSKY=0` によるフック無効化は禁止されています。"
        head = Path(tokens[0]).name
        if head == "git":
            reason = check_git_command(tokens, effective_cwd, effective_env, branch_override=branch_override)
            if reason:
                return reason
        elif head == "rm":
            reason = check_rm_command(tokens)
            if reason:
                return reason
        reason = check_secret_access(tokens)
        if reason:
            return reason
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", help="Inspect an explicit command string instead of Claude hook stdin JSON.")
    parser.add_argument("--cwd", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.command is not None:
        command = args.command
        cwd = args.cwd or Path.cwd()
    else:
        raw = sys.stdin.read()
        if not raw.strip():
            print(f"[bash_guard] 入力 JSON が空のため遮断しました。{STOP_NOTE}", file=sys.stderr)
            return 2
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"[bash_guard] 入力 JSON の解析に失敗したため遮断しました: {exc}。{STOP_NOTE}", file=sys.stderr)
            return 2
        tool_input = payload.get("tool_input") or {}
        command = tool_input.get("command") or ""
        cwd = Path(payload["cwd"]) if payload.get("cwd") else REPO_ROOT

    reason = evaluate_command(command, cwd=cwd)
    if reason:
        print(f"[bash_guard] ブロック: {reason} {STOP_NOTE}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
