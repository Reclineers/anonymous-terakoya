"""Unit tests proving anonymous-terakoya hooks block forbidden ops and check_harness detects defects."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "hooks"))

import bash_guard  # noqa: E402
import check_harness  # noqa: E402
import file_guard  # noqa: E402
import stop_gate  # noqa: E402


class TestBashGuard(unittest.TestCase):
    def test_blocks_destructive_and_protected_branch_commands(self) -> None:
        cases = [
            "git push origin develop",
            "git push origin main",
            "git -C /tmp/repo push origin HEAD:develop",
            'bash -c "git push origin refs/heads/develop"',
            'sh -c "git push --force origin feat/x"',
            "env FOO=1 git push -f origin feat/x",
            "echo ok && git reset --hard HEAD~1",
            "git clean -fd",
            "git checkout -- .",
            "git restore .",
            "git branch -D develop",
            "git commit --no-verify -m test",
            "git commit -n -m test",
            "HUSKY=0 git commit -m test",
            "rm -rf /",
            "rm -rf .git",
        ]
        for cmd in cases:
            with self.subTest(cmd=cmd):
                reason = bash_guard.evaluate_command(cmd, cwd=ROOT, env={}, branch_override="feat/test")
                self.assertIsNotNone(reason, f"Expected block for: {cmd}")

    def test_blocks_implicit_push_on_protected_branches_and_allows_feature_branch(self) -> None:
        self.assertIsNotNone(
            bash_guard.evaluate_command("git push", cwd=ROOT, env={}, branch_override="develop")
        )
        self.assertIsNotNone(
            bash_guard.evaluate_command("git push origin", cwd=ROOT, env={}, branch_override="main")
        )
        self.assertIsNone(
            bash_guard.evaluate_command(
                "git push -u origin harness/agent-harness-setup",
                cwd=ROOT,
                env={},
                branch_override="harness/agent-harness-setup",
            )
        )
        self.assertIsNone(
            bash_guard.evaluate_command(
                "git push origin develop",
                cwd=ROOT,
                env={"ALLOW_PROTECTED_PUSH": "1"},
                branch_override="develop",
            )
        )

    def test_blocks_secrets_and_allows_env_example(self) -> None:
        self.assertIsNotNone(bash_guard.evaluate_command("cat .env", cwd=ROOT, env={}))
        self.assertIsNotNone(bash_guard.evaluate_command("cat id_rsa", cwd=ROOT, env={}))
        self.assertIsNotNone(bash_guard.evaluate_command("cat server.pem", cwd=ROOT, env={}))
        self.assertIsNone(bash_guard.evaluate_command("cat .env.example", cwd=ROOT, env={}))

    def test_stdin_hook_protocol_exit_codes(self) -> None:
        script = ROOT / "tools" / "hooks" / "bash_guard.py"
        blocked = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push origin develop"}, "cwd": str(ROOT)}),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("代替手段を探さず停止", blocked.stderr)

        allowed = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": str(ROOT)}),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(allowed.returncode, 0)

        malformed = subprocess.run(
            [sys.executable, str(script)],
            input="{bad json",
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(malformed.returncode, 2)


class TestFileGuard(unittest.TestCase):
    def test_blocks_outside_repo_secrets_leaks_and_locked_harness(self) -> None:
        self.assertIsNotNone(file_guard.evaluate_file_edit("/etc/passwd", cwd=ROOT, repo_root=ROOT, env={}))
        self.assertIsNotNone(file_guard.evaluate_file_edit(".env", cwd=ROOT, repo_root=ROOT, env={}))
        self.assertIsNotNone(file_guard.evaluate_file_edit("keys/dev.pem", cwd=ROOT, repo_root=ROOT, env={}))
        self.assertIsNotNone(
            file_guard.evaluate_file_edit("REVIEW.md", cwd=ROOT, repo_root=ROOT, env={"HARNESS_LOCK": "1"})
        )

        # Dynamically assemble synthetic leak fixtures so tests do not trigger static scanners.
        synthetic_leaks = [
            "token=" + "ghp_" + "A" * 36,
            "key=" + "sk-" + "B" * 32,
            "-----BEGIN " + "RSA PRIVATE KEY-----",
            "path=" + "/Users/" + "alice" + "/workspace/demo",
            "path=" + "/home/" + "bob" + "/workspace/demo",
            "path=" + "C:\\" + "Users\\" + "carol\\demo",
        ]
        for content in synthetic_leaks:
            with self.subTest(content_prefix=content[:12]):
                self.assertIsNotNone(
                    file_guard.evaluate_file_edit(
                        "docs/experiments/sample/README.md",
                        cwd=ROOT,
                        repo_root=ROOT,
                        env={},
                        contents=[content],
                    )
                )

        self.assertIsNone(file_guard.evaluate_file_edit(".env.example", cwd=ROOT, repo_root=ROOT, env={}))
        self.assertIsNone(
            file_guard.evaluate_file_edit(
                "docs/experiments/sample/README.md",
                cwd=ROOT,
                repo_root=ROOT,
                env={},
                contents=["例: /Users/<name>/ や /home/<name>/ のような端末固有パスは入れない。"],
            )
        )
        self.assertIsNone(file_guard.evaluate_file_edit("REVIEW.md", cwd=ROOT, repo_root=ROOT, env={}))

    def test_stdin_hook_protocol_for_write_and_multiedit(self) -> None:
        script = ROOT / "tools" / "hooks" / "file_guard.py"
        leak_text = "path=" + "/home/" + "alice" + "/secret.txt"
        blocked = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps(
                {
                    "tool_name": "MultiEdit",
                    "tool_input": {
                        "file_path": "docs/experiments/sample/README.md",
                        "edits": [{"old_string": "a", "new_string": leak_text}],
                    },
                    "cwd": str(ROOT),
                }
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("代替手段を探さず停止", blocked.stderr)

        allowed = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps(
                {
                    "tool_name": "Write",
                    "tool_input": {
                        "file_path": "docs/experiments/sample/README.md",
                        "content": "# Sample\nダミーデータのみ。\n",
                    },
                    "cwd": str(ROOT),
                }
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(allowed.returncode, 0)


class TestStopGate(unittest.TestCase):
    def test_stop_hook_active_prevents_infinite_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code, msg = stop_gate.run_stop_gate({"stop_hook_active": True}, repo_root=Path(tmp))
            self.assertEqual(code, 0)
            self.assertEqual(msg, "")


class TestCheckHarness(unittest.TestCase):
    def test_recursive_dfs_catches_grandchild_missing_anchors_and_cycles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Diamond DAG + valid anchor + fenced code block false-positive check -> PASS
            (root / "root.md").write_text(
                "@a.md\n@b.md\nSee [anchor](shared.md#shared-section).\n"
                "```markdown\n@does-not-exist.md\n[bad](also-missing.md)\n```\n",
                encoding="utf-8",
            )
            (root / "a.md").write_text("@shared.md\n", encoding="utf-8")
            (root / "b.md").write_text("@shared.md\n", encoding="utf-8")
            (root / "shared.md").write_text("# Shared Section\n", encoding="utf-8")
            res = check_harness.check_references(root, [root / "root.md"])
            self.assertTrue(res.passed, res.details)

            # Broken anchor -> FAIL
            (root / "a.md").write_text("See [broken](shared.md#no-such-anchor).\n", encoding="utf-8")
            res_anchor = check_harness.check_references(root, [root / "root.md"])
            self.assertFalse(res_anchor.passed)
            self.assertTrue(any("no-such-anchor" in d for d in res_anchor.details))

            # Grandchild missing link -> FAIL
            (root / "a.md").write_text("@shared.md\n", encoding="utf-8")
            (root / "shared.md").write_text("See [missing](grandchild-missing.md).\n", encoding="utf-8")
            res_missing = check_harness.check_references(root, [root / "root.md"])
            self.assertFalse(res_missing.passed)
            self.assertTrue(any("grandchild-missing.md" in d for d in res_missing.details))

            # @path cycle -> FAIL
            (root / "shared.md").write_text("@root.md\n", encoding="utf-8")
            res_cycle = check_harness.check_references(root, [root / "root.md"])
            self.assertFalse(res_cycle.passed)
            self.assertTrue(any("循環" in d for d in res_cycle.details))

    def test_public_safety_detects_secrets_tokens_and_local_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Clean\nPlaceholder: /Users/<name>/\n", encoding="utf-8")
            res_clean = check_harness.check_public_safety(root)
            self.assertTrue(res_clean.passed, res_clean.details)

            (root / "leak.txt").write_text(
                "tok=" + "ghp_" + "Z" * 36 + "\n" + "dir=" + "/Users/" + "alice" + "/code\n",
                encoding="utf-8",
            )
            (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
            res_dirty = check_harness.check_public_safety(root)
            self.assertFalse(res_dirty.passed)
            joined = "\n".join(res_dirty.details)
            self.assertIn(".env", joined)
            self.assertIn("GitHub トークン", joined)
            self.assertIn("端末固有パス", joined)

    def test_verdict_verification_rejects_stale_missing_malformed_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "verdict.json"
            ok, msg = check_harness.verify_verdict_file(p, "run-1")
            self.assertFalse(ok)
            self.assertIn("MISSING", msg)

            p.write_text("{", encoding="utf-8")
            ok, msg = check_harness.verify_verdict_file(p, "run-1")
            self.assertFalse(ok)
            self.assertIn("INVALID", msg)

            p.write_text(json.dumps({"run_id": "old-run", "verdict": "PASS", "summary": {"passed": 6, "failed": 0}}))
            ok, msg = check_harness.verify_verdict_file(p, "run-1")
            self.assertFalse(ok)
            self.assertIn("WRONG_RUN", msg)

            p.write_text(json.dumps({"run_id": "run-1", "verdict": "FAIL", "summary": {"passed": 5, "failed": 1}}))
            ok, msg = check_harness.verify_verdict_file(p, "run-1")
            self.assertFalse(ok)
            self.assertIn("FAIL", msg)

            p.write_text(json.dumps({"run_id": "run-1", "verdict": "PASS", "summary": {"passed": 6, "failed": 0}}))
            ok, msg = check_harness.verify_verdict_file(p, "run-1")
            self.assertTrue(ok)

    def test_real_repository_passes_all_harness_checks(self) -> None:
        results = check_harness.run_all_checks(ROOT)
        failures = [r for r in results if not r.passed]
        self.assertEqual(failures, [], f"Harness checks failed: {failures}")


if __name__ == "__main__":
    unittest.main()
