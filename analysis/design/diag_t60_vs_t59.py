"""T60 d9 の L = 10 m と T59（phase1 の flat_cut）の食い違いの原因を調べる（チャンネルごとの平均・sd・φ の J・F_φφ）"""
import sys, os, math
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_t60 as c6

def load(phase1):
    c6.PREFIX_OVERRIDE.clear()
    if phase1:
        c6.PREFIX_OVERRIDE["d9"] = ("ex_ident_flat_cut_", "data/phase1/flat_cut/run_*")
    eps, info, last = c6.load_depth("d9")
    return eps, info

bins = list(range(1, 16))
out = {}
for lab, ph in [("T59", True), ("T60", False)]:
    eps, info = load(ph)
    out[lab] = (eps, info)
    print(f"== {lab}: 本数", {k: len(v) for k, v in eps.items()})
    devs = [i.get("dev95") for i in info if i.get("status") == "ok"]
    print("  dev95 中央値 %.2f cm 最大 %.2f cm" % (np.nanmedian(devs) * 100, np.nanmax(devs) * 100))
    for ch in list(c6.MEAS) + ["Fx", "Fz"]:
        X = {k: np.array([e[ch].reindex(bins).to_numpy() for e in v]) for k, v in eps.items()}
        b = X["base"]
        m = b.mean(0); sd = b.std(0, ddof=1)
        J = (X["phi_p10"].mean(0) - X["phi_m10"].mean(0)) / 20 * 25  # 範囲比あたり
        Jc = (X["c_p1p5"].mean(0) - X["c_m1p5"].mean(0)) / 3 * 30
        print(f"  {ch:6s} 平均(全区切り) {np.nanmean(m)/1e3:8.2f} kN  sd中央値 {np.nanmedian(sd)/1e3:6.2f} kN  "
              f"Jφ合計 {np.nansum(J)/1e3:8.2f}  Σ(Jφ/sd)² {np.nansum((J/sd)**2):7.1f}  Σ(Jc/sd)² {np.nansum((Jc/sd)**2):9.1f}")
    for g in ["meas", "force"]:
        T = c6.build(eps, bins, g, 1.0)
        r = c6.analyse(T, 200)
        print(f"  {g}: F_φφ {r['F'][0,0]:.1f} 水増し {r['infl'][0]:.1f} 信号 {r['Fs'][0,0]:.1f}  F_cc {r['F'][1,1]:.0f} 下限 φ {r['joint0'][0]:.3f} c {r['joint0'][1]:.3f}")
# 外れの1本を除く
eps, info = out["T60"]

print("\n== 信号のブートストラップ（B=1000）")
res = {}
for lab in ["T59", "T60"]:
    eps, info = out[lab]
    T = c6.build(eps, bins, "meas", 1.0)
    r = c6.analyse(T, 1000)
    s = r["par"]["φ"]
    sd = s["sig"] / s["ss"]
    res[lab] = (s["sig"], sd)
    print(f"  {lab}: φ の信号 {s['sig']:.1f} ± {sd:.1f}（信号 ÷ sd {s['ss']:.2f}）  c–φ の相関 {r['corr']:+.2f}  下限 φ {r['joint0'][0]:.3f}（{r['q'][0,0]:.3f}〜{r['q'][2,0]:.3f}）")
d = res["T59"][0] - res["T60"][0]
se = math.hypot(res["T59"][1], res["T60"][1])
print(f"  差 {d:.1f} ÷ 標準誤差 {se:.1f} = {d/se:.2f}")

print("\n== lift の区切りごとの Jφ/sd")
for lab in ["T59", "T60"]:
    eps, _ = out[lab]
    X = {k: np.array([e["lift"].reindex(bins).to_numpy() for e in v]) for k, v in eps.items()}
    J = (X["phi_p10"].mean(0) - X["phi_m10"].mean(0)) / 20 * 25
    sd = X["base"].std(0, ddof=1)
    print(f"  {lab}: " + " ".join(f"{x:+.1f}" for x in J / sd))

print("\n== T60：深さのずれが 4 cm を超えた記録を除く")
eps, info = out["T60"]
# load_depth の順は info の ok の順と同じ（点ごと）
bad = {}
idx = {}
for i in info:
    if i.get("status") != "ok":
        continue
    pt = i["pt"]; idx[pt] = idx.get(pt, -1) + 1
    if i["dev95"] > 0.04:
        bad.setdefault(pt, []).append(idx[pt]); print("  除く:", pt, idx[pt], "%.2f cm" % (i["dev95"] * 100))
eps2 = {k: [e for j, e in enumerate(v) if j not in bad.get(k, [])] for k, v in eps.items()}
T = c6.build(eps2, bins, "meas", 1.0)
r = c6.analyse(T, 1000)
print(f"  meas: 信号 {r['Fs'][0,0]:.1f} 下限 φ {r['joint0'][0]:.3f} c {r['joint0'][1]:.3f}")
bins_all = c6.common_bins(eps)
for lab, e_ in [("全部", eps), ("除く", eps2)]:
    T = c6.build(e_, bins_all, "meas", 1.0)
    r = c6.analyse(T, 1000)
    print(f"  L 最大（{(bins_all[-1]+1)*c6.BIN:.3f} m）{lab}: 下限 φ {r['joint0'][0]:.3f}（{r['q'][0,0]:.3f}〜{r['q'][2,0]:.3f}） c {r['joint0'][1]:.3f}  ○: c {r['par']['c']['ok']} φ {r['par']['φ']['ok']}")
