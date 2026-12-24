#!/usr/bin/env python3
"""Deterministic harness verifier for anonymous-terakoya.

Checks:
1. Root AGENTS.md exists and stays within the lean line budget (<= 120 lines).
2. CLAUDE.md delegates to @AGENTS.md without duplicating rules.
3. Recursive DFS reference check across AGENTS.md, CLAUDE.md, REVIEW.md,
   docs/agents/**, and .agents/skills/*/SKILL.md:
   - Missing targets at any depth (child, grandchild, ...) for both @path and
     relative Markdown links (ignoring fenced code blocks & inline code).
   - Strict cycle detection on @path include directives (allowing diamond DAGs).
   - Local Markdown #anchor resolution for headings and explicit <a id="...">.
4. SKILL.md YAML frontmatter structure (name + description).
5. Hook wiring (.claude/settings.json command scripts exist & parse cleanly,
   .githooks scripts exist & are executable).
6. Public safety scan across tracked and new non-ignored files:
   - Rejects secret/key files (.env except .env.example, *.pem, *.key, etc.).
   - Scans text files for leaked tokens, API keys, private key blocks, and
     local home directory paths.
7. Structured JSON verdict with run_id and standalone --verify-verdict gate.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[1].resolve()
MAX_AGENTS_LINES = 120

AT_REF_RE = re.compile(r"^\s*@([A-Za-z0-9._/@-]+)\s*$")
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
HTML_ID_RE = re.compile(r'<a\s+[^>]*id="([^"]+)"', re.IGNORECASE)
INLINE_CODE_RE = re.compile(r"`[^`]*`")
HOOK_CMD_PY_RE = re.compile(r"(?:\$CLAUDE_PROJECT_DIR/)?([\w./-]+\.py)")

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

BINARY_SUFFIXES = frozenset(
    {
        ".ico",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".avif",
        ".pdf",
        ".zip",
        ".gz",
        ".tar",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".mp4",
        ".webm",
        ".pyc",
    }
)


@dataclass
class CheckResult:
    name: str
    passed: bool
    details: list[str]


def strip_fenced_code_lines(text: str) -> list[tuple[int, str]]:
    """Yield (1-based line_no, line) excluding fenced code blocks (``` or ~~~)."""
    out: list[tuple[int, str]] = []
    in_fence: str | None = None
    for idx, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if in_fence is None:
            if stripped.startswith("```"):
                in_fence = "```"
                continue
            if stripped.startswith("~~~"):
                in_fence = "~~~"
                continue
            out.append((idx, line))
        else:
            if stripped.startswith(in_fence):
                in_fence = None
    return out


def github_slug(heading: str) -> str:
    """Compute a GitHub-style Markdown anchor slug (supporting Japanese/Unicode)."""
    cleaned = re.sub(r"`([^`]*)`", r"\1", heading)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = cleaned.strip().lower()
    chars: list[str] = []
    for ch in cleaned:
        if ch in (" ", "-"):
            chars.append("-")
        elif ch == "_":
            chars.append("_")
        else:
            cat = unicodedata.category(ch)
            if cat[0] in ("L", "N"):
                chars.append(ch)
    return "".join(chars)


def collect_anchors(path: Path) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    text = path.read_text(encoding="utf-8")
    for _, line in strip_fenced_code_lines(text):
        for match in HTML_ID_RE.finditer(line):
            anchors.add(match.group(1))
        m = HEADING_RE.match(line)
        if m:
            base = github_slug(m.group(2))
            if not base:
                continue
            seen = counts.get(base, 0)
            counts[base] = seen + 1
            anchors.add(base if seen == 0 else f"{base}-{seen}")
    return anchors


def extract_references(path: Path) -> tuple[list[tuple[int, str]], list[tuple[int, str, str | None]]]:
    """Return (@path refs, relative markdown (line_no, target_path, anchor) refs)."""
    at_refs: list[tuple[int, str]] = []
    md_refs: list[tuple[int, str, str | None]] = []
    text = path.read_text(encoding="utf-8")
    for line_no, line in strip_fenced_code_lines(text):
        at_match = AT_REF_RE.match(line)
        if at_match:
            at_refs.append((line_no, at_match.group(1)))
            continue
        sanitized = INLINE_CODE_RE.sub("", line)
        for m in MD_LINK_RE.finditer(sanitized):
            raw_target = m.group(1).strip()
            if not raw_target or raw_target.startswith(("http://", "https://", "mailto:", "tel:", "#")):
                continue
            if raw_target.startswith("<") and raw_target.endswith(">"):
                raw_target = raw_target[1:-1]
            if "#" in raw_target:
                target_part, anchor = raw_target.split("#", 1)
                anchor = unquote(anchor)
            else:
                target_part, anchor = raw_target, None
            if target_part:
                md_refs.append((line_no, unquote(target_part), anchor))
    return at_refs, md_refs


def check_references(
    root: Path,
    entry_files: list[Path],
    no_recurse_prefixes: tuple[str, ...] = (),
) -> CheckResult:
    """Recursively verify @path includes (with cycle detection) and Markdown links."""
    root = root.resolve()
    errors: list[str] = []
    at_visited: set[Path] = set()
    md_visited: set[Path] = set()
    anchor_cache: dict[Path, set[str]] = {}

    def rel_str(p: Path) -> str:
        try:
            return p.resolve().relative_to(root).as_posix()
        except ValueError:
            return str(p)

    def should_recurse(target: Path) -> bool:
        if target.suffix.lower() != ".md" or not target.is_file():
            return False
        rel = rel_str(target)
        return not any(rel.startswith(prefix) for prefix in no_recurse_prefixes)

    def verify_anchor(src: Path, line_no: int, target: Path, anchor: str | None) -> None:
        if not anchor or target.suffix.lower() != ".md" or not target.is_file():
            return
        if target not in anchor_cache:
            anchor_cache[target] = collect_anchors(target)
        if anchor not in anchor_cache[target] and github_slug(anchor) not in anchor_cache[target]:
            errors.append(f"{rel_str(src)}:{line_no}: アンカー #{anchor} が {rel_str(target)} に見つかりません")

    def dfs_at(current: Path, stack: list[Path]) -> None:
        if current in stack:
            cycle = " -> ".join(rel_str(p) for p in [*stack[stack.index(current) :], current])
            errors.append(f"@path 参照の循環を検出: {cycle}")
            return
        if current in at_visited or not current.is_file():
            return
        stack.append(current)
        at_refs, _ = extract_references(current)
        for line_no, raw in at_refs:
            candidate = (current.parent / raw).resolve()
            if not candidate.exists():
                candidate = (root / raw).resolve()
            if not candidate.exists():
                errors.append(f"{rel_str(current)}:{line_no}: @path 参照先が存在しません: @{raw}")
                continue
            if should_recurse(candidate):
                dfs_at(candidate, stack)
        stack.pop()
        at_visited.add(current)

    def dfs_md(current: Path) -> None:
        if current in md_visited or not current.is_file():
            return
        md_visited.add(current)
        at_refs, md_refs = extract_references(current)
        for line_no, raw in at_refs:
            candidate = (current.parent / raw).resolve()
            if not candidate.exists():
                candidate = (root / raw).resolve()
            if candidate.exists() and should_recurse(candidate):
                dfs_md(candidate)
        for line_no, target_part, anchor in md_refs:
            candidate = (current.parent / target_part).resolve()
            try:
                candidate.relative_to(root)
            except ValueError:
                errors.append(f"{rel_str(current)}:{line_no}: リポジトリ外への相対リンク: {target_part}")
                continue
            if not candidate.exists():
                errors.append(f"{rel_str(current)}:{line_no}: リンク先が存在しません: {target_part}")
                continue
            verify_anchor(current, line_no, candidate, anchor)
            if should_recurse(candidate):
                dfs_md(candidate)

    for entry in entry_files:
        resolved = entry.resolve()
        if not resolved.exists():
            errors.append(f"入口ファイルが存在しません: {rel_str(resolved)}")
            continue
        dfs_at(resolved, [])
        dfs_md(resolved)

    return CheckResult("recursive_references", not errors, errors)


def check_agents_budget(root: Path, max_lines: int = MAX_AGENTS_LINES) -> CheckResult:
    agents = root / "AGENTS.md"
    if not agents.is_file():
        return CheckResult("agents_md_budget", False, ["AGENTS.md が存在しません"])
    lines = agents.read_text(encoding="utf-8").splitlines()
    if len(lines) > max_lines:
        return CheckResult(
            "agents_md_budget",
            False,
            [f"AGENTS.md が {len(lines)} 行あり上限 {max_lines} 行を超えています（詳細は docs/agents/ へ分割する）"],
        )
    return CheckResult("agents_md_budget", True, [f"AGENTS.md: {len(lines)}/{max_lines} 行"])


def check_claude_delegate(root: Path) -> CheckResult:
    claude = root / "CLAUDE.md"
    if not claude.is_file():
        return CheckResult("claude_md_delegate", False, ["CLAUDE.md が存在しません"])
    content = claude.read_text(encoding="utf-8").strip()
    if content != "@AGENTS.md":
        return CheckResult(
            "claude_md_delegate",
            False,
            ["CLAUDE.md は `@AGENTS.md` の 1 行委譲にして二重管理を防いでください"],
        )
    return CheckResult("claude_md_delegate", True, ["CLAUDE.md -> @AGENTS.md"])


def check_skill_frontmatter(root: Path) -> CheckResult:
    skills = sorted(root.glob(".agents/skills/*/SKILL.md"))
    errors: list[str] = []
    for skill in skills:
        text = skill.read_text(encoding="utf-8")
        rel = skill.relative_to(root).as_posix()
        if not text.startswith("---\n"):
            errors.append(f"{rel}: YAML フロントマターがありません")
            continue
        end = text.find("\n---\n", 4)
        if end == -1:
            errors.append(f"{rel}: YAML フロントマターの閉じ `---` がありません")
            continue
        fm = text[4:end]
        if not re.search(r"^name:\s*\S+", fm, re.M):
            errors.append(f"{rel}: フロントマターに `name` がありません")
        if not re.search(r"^description:\s*\S+", fm, re.M):
            errors.append(f"{rel}: フロントマターに `description` がありません")
    return CheckResult("skill_frontmatter", not errors, errors or [f"{len(skills)} スキル確認済み"])


def check_hook_wiring(root: Path) -> CheckResult:
    errors: list[str] = []
    settings_path = root / ".claude" / "settings.json"
    if not settings_path.is_file():
        return CheckResult("hook_wiring", False, [".claude/settings.json が存在しません"])
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return CheckResult("hook_wiring", False, [f".claude/settings.json の JSON が不正です: {exc}"])

    hooks = data.get("hooks")
    if not isinstance(hooks, dict) or "PreToolUse" not in hooks or "Stop" not in hooks:
        errors.append(".claude/settings.json に PreToolUse と Stop フックの定義が必要です")
    else:
        scripts_checked = 0
        for event, entries in hooks.items():
            if not isinstance(entries, list):
                errors.append(f"hooks.{event} は配列である必要があります")
                continue
            for entry in entries:
                for hook in entry.get("hooks", []):
                    cmd = hook.get("command", "")
                    matches = HOOK_CMD_PY_RE.findall(cmd)
                    if not matches:
                        errors.append(f"hooks.{event} に Python フックスクリプトが見つかりません: {cmd}")
                        continue
                    for script_rel in matches:
                        script_path = root / script_rel
                        if not script_path.is_file():
                            errors.append(f"hooks.{event} の参照スクリプトが存在しません: {script_rel}")
                            continue
                        try:
                            ast.parse(script_path.read_text(encoding="utf-8"), filename=str(script_path))
                            scripts_checked += 1
                        except SyntaxError as exc:
                            errors.append(f"{script_rel} に構文エラーがあります: {exc}")
        if scripts_checked == 0:
            errors.append(".claude/settings.json に有効なフックスクリプトがありません")

    for hook_name in ("pre-commit", "pre-push"):
        ghook = root / ".githooks" / hook_name
        if not ghook.is_file():
            errors.append(f".githooks/{hook_name} が存在しません")
        elif not os.access(ghook, os.X_OK):
            errors.append(f".githooks/{hook_name} に実行権限がありません")

    return CheckResult("hook_wiring", not errors, errors or ["Claude hooks・.githooks の配線と構文を確認済み"])


def list_candidate_files(root: Path) -> list[Path]:
    """Return tracked and non-ignored new files (falling back to directory walk)."""
    try:
        res = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=root,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except OSError:
        res = None

    if res is not None and res.returncode == 0:
        paths: list[Path] = []
        for raw in res.stdout.split(b"\x00"):
            if not raw:
                continue
            rel = raw.decode("utf-8", errors="surrogateescape")
            p = root / rel
            if p.is_file():
                paths.append(p)
        return sorted(set(paths))

    paths = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if ".git" in rel_parts or "__pycache__" in rel_parts:
            continue
        paths.append(p)
    return sorted(paths)


def is_binary_file(path: Path) -> bool:
    if path.suffix.lower() in BINARY_SUFFIXES:
        return True
    try:
        with path.open("rb") as fh:
            chunk = fh.read(4096)
    except OSError:
        return True
    return b"\x00" in chunk


def check_public_safety(root: Path) -> CheckResult:
    root = root.resolve()
    errors: list[str] = []
    scanned = 0
    for path in list_candidate_files(root):
        rel = path.relative_to(root).as_posix()
        if any(pattern.search(rel) for pattern in SECRET_PATH_PATTERNS):
            errors.append(f"秘密情報・鍵ファイルが含まれています: {rel}")
            continue
        if is_binary_file(path):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        scanned += 1
        for line_no, line in enumerate(text.splitlines(), start=1):
            for label, pattern in CONTENT_LEAK_PATTERNS:
                if pattern.search(line):
                    errors.append(f"{rel}:{line_no}: {label}の混入を検出しました")
    return CheckResult("public_safety", not errors, errors or [f"{scanned} ファイルの公開安全スキャン通過"])


def run_all_checks(root: Path = REPO_ROOT) -> list[CheckResult]:
    entry_files = [root / "AGENTS.md", root / "CLAUDE.md", root / "REVIEW.md"]
    entry_files.extend(sorted((root / "docs" / "agents").glob("*.md")))
    entry_files.extend(sorted(root.glob(".agents/skills/*/SKILL.md")))
    return [
        check_agents_budget(root),
        check_claude_delegate(root),
        check_references(root, entry_files),
        check_skill_frontmatter(root),
        check_hook_wiring(root),
        check_public_safety(root),
    ]


def verify_verdict_file(path: Path, expected_run_id: str) -> tuple[bool, str]:
    """Verify structured verdict file freshness (run_id) and PASS status."""
    if not path.is_file():
        return False, f"MISSING: verdict ファイルが存在しません: {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"INVALID: JSON の読み込みに失敗しました: {exc}"
    if not isinstance(data, dict):
        return False, "INVALID: JSON ルートがオブジェクトではありません"
    if data.get("run_id") != expected_run_id:
        return False, f"WRONG_RUN: run_id 不一致（expected={expected_run_id}, actual={data.get('run_id')}）"
    summary = data.get("summary")
    if (
        not isinstance(summary, dict)
        or not isinstance(summary.get("failed"), int)
        or not isinstance(summary.get("passed"), int)
    ):
        return False, "INVALID: summary スキーマが不正です"
    if data.get("verdict") != "PASS" or summary["failed"] != 0 or summary["passed"] < 1:
        return False, f"FAIL: verdict={data.get('verdict')} passed={summary['passed']} failed={summary['failed']}"
    return True, f"PASS: run_id={expected_run_id} ({summary['passed']} checks passed)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--run-id", default="local")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--verify-verdict", type=Path, default=None)
    parser.add_argument("--expected-run-id", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    if args.verify_verdict is not None:
        if not args.expected_run_id:
            print("--verify-verdict には --expected-run-id が必要です", file=sys.stderr)
            return 2
        ok, msg = verify_verdict_file(args.verify_verdict, args.expected_run_id)
        print(msg, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    results = run_all_checks(args.root.resolve())
    passed = sum(1 for r in results if r.passed)
    failed = len(results) - passed
    verdict = "PASS" if failed == 0 else "FAIL"

    payload = {
        "run_id": args.run_id,
        "verdict": verdict,
        "summary": {"passed": passed, "failed": failed},
        "checks": [asdict(r) for r in results],
    }
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for r in results:
        if r.passed and args.quiet:
            continue
        status = "PASS" if r.passed else "FAIL"
        stream = sys.stdout if r.passed else sys.stderr
        print(f"[{status}] {r.name}", file=stream)
        for line in r.details:
            print(f"  - {line}", file=stream)

    if not args.quiet or failed:
        stream = sys.stdout if failed == 0 else sys.stderr
        print(f"Verdict: {verdict} ({passed}/{len(results)} passed)", file=stream)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
