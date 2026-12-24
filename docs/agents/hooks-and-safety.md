# Hook と安全境界（anonymous-terakoya）

「本当に守らないと困る規則」は文書のお願いに留めず、決定論的な hook と CI で止める。判断が必要な方針だけを [AGENTS.md](../../AGENTS.md) と `docs/agents/` に置く。

## 層ごとの役割分担

| 層 | 置き場所 | 担う境界 |
|---|---|---|
| 実行時遮断（PreToolUse） | [.claude/settings.json](../../.claude/settings.json)、[tools/hooks/bash_guard.py](../../tools/hooks/bash_guard.py)、[tools/hooks/file_guard.py](../../tools/hooks/file_guard.py) | 破壊的 Git 操作、`develop`/`main` 直接 push、`--no-verify`、秘密情報参照、リポジトリ外書込、トークン・秘密鍵・端末パスの書き込み |
| 完了時ゲート（Stop） | [tools/hooks/stop_gate.py](../../tools/hooks/stop_gate.py) | 変更があるセッション終了時のハーネス整合チェック（`stop_hook_active` で無限ループ防止） |
| Git ローカル検査 | [.githooks/pre-commit](../../.githooks/pre-commit)、[.githooks/pre-push](../../.githooks/pre-push) | Claude Code 以外の実行経路（Codex・手動 Git 等）に対する同じ禁止境界の適用 |
| 構造・公開安全・回帰検証（CI） | [tools/check_harness.py](../../tools/check_harness.py)、[.github/workflows/harness-ci.yml](../../.github/workflows/harness-ci.yml) | 指示書サイズ、参照切れ・循環の再帰検査、hook 配線、公開安全スキャン、単体テスト・試作品テスト |
| 方針・判断（文書） | [AGENTS.md](../../AGENTS.md)、`docs/agents/*.md`、[REVIEW.md](../../REVIEW.md) | 目的、PR 分離、例外時の判断、独立レビュー基準 |

## Hook の遮断対象と明示解除

1. **`bash_guard.py`（PreToolUse: `Bash`）**
   - `git -C ...`、`bash -c "..."`、`sh -c "..."`、`env ...`、コマンド連結（`&&` / `||` / `;` / `|`）を展開して検査する。
   - 遮断対象:
     - `git push --force` / `-f` / `--force-with-lease` / `--mirror`、`git reset --hard`、`git clean -f`、`git checkout -- .`、`git restore .`、`git branch -D develop` 等
     - `develop` / `main` への直接 push（明示承認後に `ALLOW_PROTECTED_PUSH=1` で解除可）
     - `--no-verify` / `git commit -n` / `HUSKY=0` による検証回避
     - 広範囲の `rm -rf`（`/`、`~`、`.`、`..`、`*`、`.git`）
     - `.env`（`.env.example` は許可）・秘密鍵ファイル（`id_rsa`、`id_ed25519`、`credentials.json`、`*.pem`、`*.key`、`*.p12`）へのアクセス
   - 遮断時は終了コード `2` と理由を返し、「代替手段を探さず停止し、ユーザーに確認すること。」を明記する。

2. **`file_guard.py`（PreToolUse: `Edit|Write|MultiEdit`）**
   - 遮断対象:
     - リポジトリ外パスへの書き込み
     - `.env`（`.env.example` は許可）・秘密鍵ファイルへの書き込み
     - 公開リポ向けコンテンツ漏洩スキャン（GitHub トークン、API キー、秘密鍵ブロック、`/Users/<name>/`・`/home/<name>/`・`C:\Users\<name>\` のような実ユーザー名を含む端末固有パス）
     - `HARNESS_LOCK=1` 設定時のハーネス設定・CI・hook・`REVIEW.md` の変更（自律ループ中のオラクル改ざん防止）

3. **`stop_gate.py`（Stop）**
   - 入力 JSON の `stop_hook_active` が真なら即座に終了コード `0` で抜ける（無限ループ防止）。
   - 作業ツリーに未コミット変更がない場合も即座に `0` で抜ける。
   - 変更がある場合のみ `python3 tools/check_harness.py --quiet` を実行し、失敗時のみ終了コード `2` で差し戻す。

## 限界と保守

- **サンドボックスの前提**: hook はツール呼び出しの直前検査であり、スクリプト経由の任意ファイル読み取りやプロセス分離の代替にはならない。信頼できない外部コードや未検証ツールの隔離には OS / コンテナサンドボックスを使う。
- **Hook 自体の検証**: hook を変更したら必ず [tools/tests/test_harness_and_hooks.py](../../tools/tests/test_harness_and_hooks.py) で「止めるべき操作が止まり、通常操作が通る」ことを確認する。
- **見直し**: 誤検知で作業を阻害するルールは放置せず、条件を狭めるか外して再評価する。
