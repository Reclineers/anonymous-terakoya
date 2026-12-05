# 全レビューが見落とす欠陥は、指摘を集めた正解表に現れない

## 背景

元記事は、複数のAIレビュー手法が挙げた確認済み指摘の和集合を、取りこぼし評価の基準にした。基準を作る方式が共通で見落とした場合、再現率の分母がどう変わるかを小さく確かめた。 [元記事](https://zenn.dev/shimpeiws/articles/aad0a8e165bad7)

## 再現手順

架空の請求処理に既知欠陥6件、レビューA・Bに重複・誤指摘を置いた。両者の生の指摘7件を5種類にまとめ、誤指摘1種類を除いた4件をプールとした。プールを固定したまま、比較用Cと各方式・併用の再現率を独立正解と比較した。

```bash
python3 -IB - <<'PY'
import platform

truth = {
    1: "明細の最終行が集計から漏れる",
    2: "空の明細で平均を計算すると停止する",
    3: "割引の終了日当日に通常価格になる",
    4: "返品数量の符号が逆になる",
    5: "重大：再試行で同じ請求を二重計上する",
    6: "重大：取消処理が別の請求の残高を消す",
}
a = [1, 2, 2, 99]  # 99 は仕様どおりの丸めへの誤指摘
b = [2, 3, 4]
c = [2, 3, 4, 5]  # 比較専用
gold = set(truth)

def make_pool(reports):
    return set(reports) & gold

def recall(reports, reference):
    if reference:
        return len(set(reports) & reference), len(reference)
    return None

def show(score):
    return "未定義" if score is None else "%d/%d" % score

pool = make_pool(a + b)
assert (len(a + b), len(set(a + b)), len(pool), len(gold)) == (7, 5, 4, 6)
assert pool == {1, 2, 3, 4}
assert set(a + b) - gold == {99}
assert {i: truth[i] for i in gold - pool} == {
    5: "重大：再試行で同じ請求を二重計上する",
    6: "重大：取消処理が別の請求の残高を消す",
}
assert gold - set(a + b + c) == {6}
print(platform.system(), platform.machine(), platform.python_implementation(),
      platform.python_version())
print("方式 プール基準 既知正解基準")
for name, reports, expected in [
    ("A", a, ((2, 4), (2, 6))),
    ("B", b, ((3, 4), (3, 6))),
    ("A+B", a + b, ((4, 4), (4, 6))),
    ("C", c, ((3, 4), (4, 6))),
    ("A+B+C", a + b + c, ((4, 4), (5, 6))),
]:
    scores = recall(reports, pool), recall(reports, gold)
    assert scores == expected
    print(name, *map(show, scores))
empty = make_pool([99])
assert empty == set()
assert recall(c, empty) is None
assert recall([], gold) == (0, 6)
print("空プール", show(recall(c, empty)))
print("全テスト通過")
PY
```

隔離Codex: Linux x86_64 / CPython 3.12.14。親Dotも Linux x86_64 / CPython 3.12.16 で同じコードと全テストを再実行。依存なし。

## 結果

A 2/4対2/6、B 3/4対3/6、A+B 4/4対4/6、C 3/4対4/6、A+B+C 4/4対5/6。Cはプールにない二重計上を発見。取消時の誤消去は全方式で漏れた。空のプールは再現率未定義、独立正解6件に指摘なしなら0/6。

## 限界

欠陥照合と誤指摘の除去はIDで完全にできる設定。実際のClaude Code、yuurei、実PR、レビューの独立性や品質は未検証。測ったのは固定集合を採点する分母の挙動だけ。

## 変更範囲

この日本語レポート1ファイルのみ。実行用コードは本文に同梱。
