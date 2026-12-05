---
name: terakoya-experiment
description: Use in anonymous-terakoya to turn a technical question into a reproducible experiment, decide whether a standalone prototype is warranted, and prepare a Japanese result or design PR.
---

# 寺子屋の実験を進める

1. 「何を知りたいか」「どこまで確かめれば完了か」を一文ずつ書く。用語が曖昧なときは、具体例に名前を付けて問いを言い直す。その用語を採用すると何を測るかが変わる場合だけ説明を加える。
2. 比較条件を揃え、対象の機能を実際に通ったかを確認する。例がゼロ件のまま全件成功扱いにならないようにする。反例か境界例を少なくとも一つ用意し、失敗が観測できることを確認する。
3. 記事の主張、観測、解釈、未確認事項を混ぜない。再現できる小さなレポートは `docs/experiments/` に、別案の比較や設計判断は `docs/design/` に日本語で残す。
4. 既存のやり方で十分ならそこで終える。繰り返し使う明確な場面があるなら、独立した試作品を `services/<slug>/` に作る。ダミー入力と起動・テスト手順を添え、レポートとは別の下書きPRにする。新規の外部依存が必要なら、最小例で済まない理由と影響を明らかにする。

このスキルは自作の手順であり、外部プラグインを起動しない。用語を言い直す発想の参考：[pstack の reframe](https://github.com/cursor/plugins/blob/main/pstack/skills/reframe/SKILL.md)。
