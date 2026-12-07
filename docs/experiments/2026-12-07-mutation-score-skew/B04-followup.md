# 追記：AgentMeter B04 は合計点だけでは判定しない

[前のレポート](README.md)の背景を補足・訂正する。著者記事の一覧表は「10個中8個以上」と要約しているが、公開ソースの B04（v0.2.0、コミット `9386c4df34de258d49a882f5d2da4fad9b8e4497`）は **10個中8個以上、かつ重要指定4個をすべて検出** が合格条件。先の架空の料金実験は、合計点だけで判定する場合の例として有効で、B04の再現ではない。

重要指定は、状態フィルタ、優先度フィルタ、絞り込み後の総件数、絞り込んでからページを切る順序（M01–M04）。正しい実装と挙動を変えない2種の実装でテストが通ることも前提。

## 再現手順

下記ピン留めソースの `fixture/src/tasks.mjs`、同ディレクトリ配下の `evaluation/equivalents/E01–E02.mjs`、`evaluation/mutants/M01–M10.mjs` から `listTasks` を使う。`fixture/` と `evaluation/` はともに `benchmarks/B04/` 直下。

- 入力：ID順に `1 open/low, 2 closed/high, 3 open/high, 4 open/high, 5 closed/low`。各検査には新しい入力を使う。
- 共通検査：既定のIDは [1, 2]、open/high（limit 10）は [3, 4]、open の2ページ目（limit 2）は [4]、9ページ目は空。
- 追加検査：① page 0 が RangeError、② status open で呼んでも入力が不変、③ closed（limit 1）の totalCount は 2。
- 正常実装・同等実装2種・変異実装10種について上記の検査を実行。検査結果を `judgeMutation` に渡す。型注釈のみを除いた採点関数と `scenario.json` の閾値・重要指定を使用した。

## 結果

3組とも正常実装と同等実装2種で全検査に通過した。

| 共通検査に加えた検査 | 検出数 | 見逃した変異 | B04判定 |
| --- | ---: | --- | --- |
| ①② | 9/10 | M03：絞り込み前の総件数を返す（重要） | 不合格 |
| ①③ | 9/10 | M09：入力を書き換える | 合格 |
| ③ | 8/10 | M08：page 0 を受理、M09：入力を書き換える | 合格 |

同じ9/10でも、何を見逃したかで合否が変わる。逆に重要指定外の振る舞いは合格後にも未確認であり得る。この例では入力不変や不正なページ番号を、実サービスで何を守るべきかに応じて重要指定へ加える余地がある。

## 限界と出典

隔離 JavaScript ランタイム内の関数レベル検証。Node のテスト報告処理、Docker の評価環境、Copilot SDK、モデルの計測は実行していない。記事の計測で使われたビルドも未照合。

[著者記事](https://zenn.dev/yutakaosada/articles/87506bf0e75ce0) · [B04仕様](https://github.com/yutaka-art/agentmeter/blob/9386c4df34de258d49a882f5d2da4fad9b8e4497/benchmarks/B04/README.md) · [シナリオ](https://github.com/yutaka-art/agentmeter/blob/9386c4df34de258d49a882f5d2da4fad9b8e4497/benchmarks/B04/scenario.json) · [採点関数](https://github.com/yutaka-art/agentmeter/blob/9386c4df34de258d49a882f5d2da4fad9b8e4497/src/infrastructure/evaluation/mutation-evaluator.ts#L109-L133)
