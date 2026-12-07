# 同じ近傍数でも、遠い方向への1本が到達性を変える

## 背景

[EdgeVDB v1 §4](https://arxiv.org/html/2612.07423v1#S4) は、ベクトル検索の近傍グラフで距離だけを見て辺を残すと、別の領域への道を失いうると整理している。端末上の速度ではなく、同じ出次数でも「どこへ行けるか」が変わる最小例を確認した。

## 再現手順

以下を `python3 -IB -` の標準入力から実行。比較する2方式は、近い順で上限まで選ぶ方式と、既に採用した点により近い候補を後回しにして、空枠だけ近い順で補う方式。

```python
import platform
print(platform.python_implementation(), platform.python_version(),
      platform.system(), platform.machine())

def graph(x, diverse, m=2):
    edges = {}
    for u in x:
        order = sorted((v for v in x if v != u),
                       key=lambda v: (abs(x[v] - x[u]), v))
        chosen = []
        if diverse:
            for v in order:
                if all(abs(x[v] - x[w]) >= abs(x[v] - x[u]) for w in chosen):
                    chosen.append(v)
                    if len(chosen) == m:
                        break
        chosen.extend(v for v in order if v not in chosen)
        edges[u] = chosen[:m]
        assert len(set(edges[u])) == m
    return edges

def reachable(g):
    seen, todo = {"A"}, ["A"]
    while todo:
        for v in g[todo.pop()]:
            if v not in seen:
                seen.add(v)
                todo.append(v)
    return "".join(sorted(seen))

def greedy(x, g):
    path = ["A"]
    while True:
        u = path[-1]
        v = min(g[u], key=lambda w: (abs(x[w] - x["T"]), w))
        if abs(x[v] - x["T"]) >= abs(x[u] - x["T"]):
            return ">".join(path)
        path.append(v)

for case, coords in [("main", (0, 1, 3, -10)), ("control", (0, 1, 10, 11))]:
    x = dict(zip("ABCT", coords))
    for diverse in (False, True):
        g = graph(x, diverse)
        print(case, "diverse" if diverse else "closest",
              " ".join(u + ">" + "".join(g[u]) for u in x),
              "reach=" + reachable(g), "greedy=" + greedy(x, g))
```

## 結果

主例は A=0、B=1、C=3、T=−10。全点の出次数は2。近い2点を選ぶと A→B,C となり、A・B・Cの出辺は3点の中に閉じ、何手進めてもTには届かない。多様性を優先すると、Cは既に選んだBにより近いので外れ、反対側のTが入り、A→Tの1手で届いた。対照 A=0、B=1、C=10、T=11 では両方式とも辺が一致し、A→C→Tで到達。全候補・空枠補充の条件下では、出次数1では両方式が同じ、出次数2で3点なら他の2点を両方取るため、差が出る最小は4点。

```text
CPython 3.12.14 Linux x86_64
main closest A>BC B>AC C>BA T>AB reach=ABC greedy=A
main diverse A>BT B>AC C>BA T>AB reach=ABCT greedy=A>T
control closest A>BC B>AC C>TB T>CB reach=ABCT greedy=A>C>T
control diverse A>BC B>AC C>TB T>CB reach=ABCT greedy=A>C>T
```

## 限界

単層・有向・全候補の自作モデル。実装の挿入順・逆辺、HNSWの階層、実データの再現率、Androidの速度やアプリ本体は検証していない。

## 環境

Codexクラウドの標準Python（CPython 3.12.14、Linux x86_64、標準ライブラリのみ）。Dot側のCPython 3.12.16で出力4行を再確認。

## 出典

- [EdgeVDB v1（2026-12-04提出、プレプリント）](https://arxiv.org/abs/2612.07423)
