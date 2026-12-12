"""T58：check_t58.py の JSON から、深さ × 組の判定・cos・相関・下限を、雑音の下限 0.5・1・2 倍と区切り 0.3125 m で並べる"""
import json, sys
D = "data/screening/t58"
def ld(n):
    return json.load(open(f"{D}/{n}.json", encoding="utf-8"))["rows"]
F = {f: ld(f"check_t58_floor{f}") for f in ("0.5", "1", "2")}
B = {f: ld(f"check_t58_bin03125_floor{f}") for f in ("0.5", "1", "2")}
ok = lambda r, n: ("○" if r["ok"][n] else "×")
def cell(r):
    return (f"c {ok(r,'c')}{r['sig']['c']:.1f}・ρ {ok(r,'ρ')}{r['sig']['ρ']:.1f}｜cos {r['cos_sig']:+.2f}｜相関 {r['corr']:+.2f}"
            f"｜下限 {r['lb']['c']:.3f}・{r['lb']['ρ']:.3f}｜正定値 {r['pd']:.0%}")
region = sys.argv[1] if len(sys.argv) > 1 else "すべて"
print(f"## 区切り：{region}\n")
print("| 水準 | 組 | 下限 ×0.5 | 下限 ×1 | 下限 ×2 |\n|---|---|---|---|---|")
for lv in ("m2", "d0", "d2", "d5"):
    for g in ("力だけ", "実機で測れる力", "力以外のすべて", "実機で測れるものすべて", "すべて"):
        k = f"{lv}|{region}|{g}"
        if k in F["1"]:
            print(f"| {lv} | {g} | " + " | ".join(cell(F[f][k]) for f in F) + " |")
print(f"\n## 区切り 0.3125 m（{region}）\n")
print("| 水準 | 組 | 0.625 m（×1） | 0.3125 m ×0.5 | 0.3125 m ×1 | 0.3125 m ×2 |\n|---|---|---|---|---|---|")
for lv in ("m2", "d0", "d2", "d5"):
    for g in ("力だけ", "実機で測れる力"):
        k = f"{lv}|{region}|{g}"
        if k in B["1"]:
            print(f"| {lv} | {g} | {cell(F['1'][k])} | " + " | ".join(cell(B[f][k]) for f in B) + " |")
