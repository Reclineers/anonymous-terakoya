# 変異テストで8割を超えても、重要な境界が抜ける

## 背景

AgentMeterのB04は、エージェントが書いたテストを10個の変異実装のうち8個以上で失敗させられるかで評価する。件数を合計するだけで、異なる仕様観点の抜けをどこまで見分けられるかを確認した。 [著者記事](https://zenn.dev/yutakaosada/articles/87506bf0e75ce0)

## 再現手順

0〜5回の仕様を0・100・200・300・400・400円に固定。通常単価の変異8個、未利用時課金1個、上限超過1個を自作。正解と10変異の出力列が全6入力で互いに異なることを確認。2回だけを試す組と、0・5回を加える組を、件数と各観点の検出率の単純平均で採点した。

Python 3の標準ライブラリだけで実行できる。

```python
import platform
from fractions import Fraction

# 0～5回利用したときの確定料金表（円）
spec = (0, 100, 200, 300, 400, 400)
domain = range(len(spec))

def fee(n, rate=100, idle=0, cap=400):
    return idle if n == 0 else min(rate * n, cap)

suites = {"ordinary": (2,), "extended": (2, 0, 5)}
def detects(fn, cases):
    return any(fn(n) != spec[n] for n in cases)

print(platform.system(), platform.machine(), platform.python_implementation(),
      platform.python_version())
assert not detects(fee, domain)
for name, cases in suites.items():
    assert not detects(fee, cases)
    print("reference", name, cases, "PASS")

groups = {
    "rate": [dict(rate=r) for r in (96, 97, 98, 99, 101, 102, 103, 104)],
    "idle": [dict(idle=100)],
    "cap": [dict(cap=500)],
}
profiles = {spec}
for group, variants in groups.items():
    for params in variants:
        outputs = tuple(fee(n, **params) for n in domain)
        assert outputs not in profiles
        profiles.add(outputs)
assert len(profiles) == 11
print("distinct profiles including reference:", len(profiles), "on", len(domain), "inputs")

for name, cases in suites.items():
    counts = []
    for variants in groups.values():
        hits = sum(detects(lambda n: fee(n, **p), cases) for p in variants)
        counts.append((hits, len(variants)))
    expected = [(8, 8), (0, 1), (0, 1)] if name == "ordinary" else [(8, 8), (1, 1), (1, 1)]
    assert counts == expected
    raw = Fraction(sum(h for h, t in counts), sum(t for h, t in counts))
    balanced = sum(Fraction(h, t) for h, t in counts) / len(counts)
    def verdict(score):
        return "PASS" if score >= Fraction(8, 10) else "FAIL"
    print(name, "rate/idle/cap", counts, "raw", raw, verdict(raw),
          "equal-group", balanced, verdict(balanced))
```

## 結果

正しい実装で両方のテストが通過。通常ケースのみは観点別8/8・0/1・0/1で素点8/10（合格）、等配点1/3（同じ8割基準で不合格）。境界を追加すると10/10、等配点3/3。失敗すると困る仕様は、合計点とは別に観点と最低条件を明示するのが有効。

環境：隔離クラウド Linux x86_64 / Codex CPython 3.12.14 / Dot再実行 3.12.16、標準ライブラリのみ。

## 限界

変異の配分と仕様観点は説明用の設定。AgentMeter本体、Copilot SDK、モデル比較、および元記事のB04の変異配分は未検証。同じ偏りが実際のB04にもあるとは言えない。

## 変更範囲

このレポートの新規追加のみ。既存のサービス・設定・CIは変更しない。
