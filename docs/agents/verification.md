# 検証と CI（anonymous-terakoya）

完了の判断は「実行可能な検査の結果」に結び付ける。終了コード `0` だけでなく、出力の鮮度（`run_id`）と構造化された判定を確認する。

## ローカル実行コマンド

リポジトリのルートで実行する。すべてオフラインで動作する。

```bash
# 1. ハーネス構造・参照切れ（再帰DFS）・hook 配線・公開安全スキャンの検査
python3 tools/check_harness.py

# 2. 構造化判定ファイルの出力と鮮度照合（CI と同等の確認）
python3 tools/check_harness.py --run-id local-check --json-out /tmp/terakoya-harness-verdict.json
python3 tools/check_harness.py --verify-verdict /tmp/terakoya-harness-verdict.json --expected-run-id local-check

# 3. hook とハーネス検査器自体の単体テスト
python3 -m unittest discover -s tools/tests -v

# 4. 既存 HTML デモ（境目）の状態遷移テスト
node services/image-wipe/state-test.cjs services/image-wipe/index.html
```

## Git hook の有効化

Claude Code 以外（Codex・手動 `git` 等）でも同じ保護を効かせる場合、ローカルで一度だけ実行する。

```bash
git config core.hooksPath .githooks
```

## テスト設計の注意点

- **正常例と境界例を揃える**: 動く成果物や検証スクリプトには正常例と境界例（または反例）を必ず用意し、失敗が観測できることを確かめる。未実施のテストは未実施と書く。
- **重要な不変条件は個別ゲートにする**: 合計件数だけで完了とせず、欠落してはいけない条件（参照切れ 0 件、公開安全違反 0 件、`stop_hook_active` での停止など）を独立して合否判定する。

## CI ワークフローの役割分担

| ワークフロー | 発火条件 | 役割 |
|---|---|---|
| [harness-ci.yml](../../.github/workflows/harness-ci.yml) | `develop` / `main` 向けの `pull_request` と `push` | ハーネス構造・参照切れ・公開安全スキャン（`run_id` 付き判定照合）、hook 単体テスト、既存試作品テスト |
| [experiment-pr.yml](../../.github/workflows/experiment-pr.yml) | 同一リポ内の `codex/experiments-*` → `develop` の `pull_request` | `docs/experiments/`・`docs/design/` 配下の新規 Markdown 追加のみに限定する差分範囲検査 |
