"""T56：check_screen.py の JSON（--json）から、案 × チャンネルの組のまとめの表を作る。
使い方：python3 analysis/screening/summarize_screen.py data/screening/t56/check_screen_floor{1,0.5,2}.json > まとめ.md
1つ目の JSON を主の結果とし、ほかの JSON とは判定（○/×）が変わった行だけを挙げる。"""
import json, sys

files = sys.argv[1:]
R = [json.load(open(f, encoding="utf-8")) for f in files]
main = R[0]
plans = sorted({k.split("|")[0] for k in main})
subs = []
for k in main:
    p, s, g = k.split("|")
    if (p, s) not in subs:
        subs.append((p, s))
groups = []
for k in main:
    g = k.split("|")[2]
    if g not in groups:
        groups.append(g)
ok = lambda b: "○" if b else "×"
print(f"# T56 まとめ（主：{files[0]}）\n")
for p, s in subs:
    print(f"## {p}：{s}\n")
    print("| 組 | 成分 | c 判定 | ρ 判定 | cos（F そのまま） | 相関（F そのまま） | 相関 5〜95% | 正定値 | 下限 c・ρ（2つ同時） | κ の最大 |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for g in groups:
        r = main.get(f"{p}|{s}|{g}")
        if not r:
            continue
        b = r["boot"]
        print(f"| {g} | {r['d']} | {ok(r['ok']['c'])} | {ok(r['ok']['ρ'])} | {r['cos']:+.2f} | {r['corr']:+.2f} | {b[0]:+.2f}〜{b[2]:+.2f} | "
              f"{r['pd']:.0%} | {r['lb']['c']:.3f}・{r['lb']['ρ']:.3f} | {r['kappa']:.2f} |")
    print()
print("## S0 からの変化（すべての区間）\n")
print("| 組 | " + " | ".join(f"{p}：cos / 相関 / 判定 c・ρ" for p in plans) + " |")
print("|---|" + "---|" * len(plans))
for g in groups:
    cells = []
    for p in plans:
        r = main.get(f"{p}|すべての区間|{g}")
        cells.append(f"{r['cos']:+.2f} / {r['corr']:+.2f} / {ok(r['ok']['c'])}{ok(r['ok']['ρ'])}" if r else "")
    print(f"| {g} | " + " | ".join(cells) + " |")
print()
print("## 雑音の下限の倍率で判定が変わった行\n")
for f, Rx in zip(files[1:], R[1:]):
    ch = []
    for k, r in main.items():
        o = Rx.get(k)
        if not o:
            continue
        for n in ("c", "ρ"):
            if o["ok"][n] != r["ok"][n]:
                ch.append(f"{k.replace('|', '・')} の {n}：{ok(r['ok'][n])} → {ok(o['ok'][n])}（相関 {r['corr']:+.2f} → {o['corr']:+.2f}）")
    print(f"- {f}：" + ("変化なし" if not ch else ""))
    for c in ch:
        print(f"  - {c}")
print()
print("## κ > 2 の行（主）\n")
for k, r in main.items():
    if r["kappa"] > 2:
        print(f"- {k.replace('|', '・')}：κ の最大 {r['kappa']:.2f}")
