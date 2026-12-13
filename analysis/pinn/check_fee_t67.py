"""
T67 手順2：FEE の −F_x への当てはまりの確認（A の幾何、学習 240 本、区切り 1〜12）。

置き場所: analysis/pinn/check_fee_t67.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/check_fee_t67.py [--ds data/pinn/t67/dataset_fee.npz] [--out data/pinn/t67]

決定：notes の decisions/2026-12-13_PINNの損失の形と第一版の比較.md、decisions/2026-12-13_FEEの向きの扱いとT67の再開.md
  - 幾何は A：α = blade_alpha_deg（McKyes の幾何）、δ = 22.62°（phase1 で固定）、McKyes の向き。FEE の項は −F_x だけ。
  - 止める条件：−F_x の比（記録 ÷ FEE）の中央値が 0.1 未満か 10 超、または解けない区切りがある。
出力：check_fee_t67.md（数字）、fig_t67_fee_ratio.png（比の区切りごとの図、c・φ で色分け）、check_fee_t67.json（判定に使う数字）。
参考として、1回目（停止）の換算 × 向きの4通りの比べ（B・C・D）も末尾に残す。
"""
import argparse
import json
import math
import os
import sys

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fee as F                                  # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
VARIANTS = [
    ("A", "a", +1.0, "α = blade_alpha_deg（≈71.6°）、McKyes の向き（採用）"),
    ("B", "180-a", +1.0, "α = 180° − blade_alpha_deg（≈108.4°）、McKyes の向き"),
    ("C", "180-a", -1.0, "α = 180° − blade_alpha_deg、関門5 の向き"),
    ("D", "a", -1.0, "α = blade_alpha_deg、関門5 の向き（幾何と向きの組が食い違う）"),
]


def r2(y, f):
    return float(1 - ((y - f) ** 2).sum() / ((y - y.mean()) ** 2).sum())


def pct(x, ps=(5, 25, 50, 75, 95)):
    return " / ".join(f"{v:.3g}" for v in np.percentile(x, ps))


def sub(ds, m):
    n = len(ds["split"])
    return {k: (v[m] if isinstance(v, np.ndarray) and v.ndim and v.shape[0] == n else v) for k, v in ds.items()}


def fee_x(ds, conv="a", vsign=1.0, delta=F.DELTA_DEG):
    g = F.geom_from_npz(ds, conv=conv)
    c = torch.as_tensor(ds["y"][:, 0:1])
    ph = torch.as_tensor(ds["y"][:, 1:2])
    hx, vz, t = F.fee(g["d"], g["alpha"], g["V"], c, ph, g["w"], delta_deg=delta, vsign=vsign, terms=True)
    return hx.numpy(), vz.numpy(), {k: v.numpy() for k, v in t.items()}, g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ds", default="data/pinn/t67/dataset_fee.npz")
    ap.add_argument("--out", default="data/pinn/t67")
    a = ap.parse_args()
    out_dir = os.path.join(WS, a.out)
    os.makedirs(out_dir, exist_ok=True)
    full = dict(np.load(os.path.join(WS, a.ds)))
    tr = full["split"] == "train"
    ds = sub(full, tr)
    fx, fz = (x.numpy() for x in F.forces_from_npz(ds))
    c, phi = ds["y"][:, 0], ds["y"][:, 1]
    hx, vz, t, g = fee_x(ds)
    ok = np.isfinite(hx)
    L = []
    o = L.append
    o("# T67 手順2：FEE の −F_x への当てはまり（A の幾何）\n")
    o(f"- データ：`{a.ds}` の学習 {tr.sum()} 本 × 区切り 1〜12（{ok.size} 区切り）。真の (c, φ) を与える。")
    o(f"- 幾何：A。α = `blade_alpha_deg`（刃先→上端のベクトルと後ろ向きの水平のなす角、中央値 {np.median(g['alpha'].numpy()):.2f}°。"
      "McKyes のくさびの上面 d·(cot α + cot β) に合う）。")
    o(f"- 定数：δ = {F.DELTA_DEG}°（摩擦係数 0.4167。notes の docs/phase1.md §3、decisions/2026-11-17_δは同定対象外として固定する.md）、"
      f"c_a = 0、地表の傾き 0、γ = ρg、ρ = {F.RHO:.0f} kg/m³、s = {F.SWELL}、Q = (ρ/s)·g·V（V = `pile_volume_vis` の区切りの平均）、"
      f"N_Q = 1/den。β は {float(F.BETA_GRID[0]):.0f}〜{float(F.BETA_GRID[-1]):.0f}° を {float(F.BETA_GRID[1] - F.BETA_GRID[0])}° おきに探す。")
    o("- −F_x の FEE = F·sin(α + δ)。FEE の項は −F_x だけに当てる（−F_z は使わない）。\n")

    # 止める条件
    ratio = fx / hx
    med = float(np.median(ratio[ok]))
    stop = []
    if (~ok).any():
        bad_ep = np.where((~ok).any(1))[0]
        stop.append(f"解けない区切り {(~ok).sum()}（{len(bad_ep)} 本、c {c[bad_ep].min():.0f}〜{c[bad_ep].max():.0f} Pa、"
                    f"φ {phi[bad_ep].min():.1f}〜{phi[bad_ep].max():.1f}°）")
    if not 0.1 <= med <= 10:
        stop.append(f"比の中央値 {med:.3g}")
    o("## 止める条件\n")
    o(f"- 解けない区切り：{(~ok).sum()} / {ok.size}。比（記録 ÷ FEE）の中央値：{med:.3f}。→ {'；'.join(stop) or '当たらない'}\n")

    # 比の分布と決定係数
    y, f = fx[ok], hx[ok]
    o("## 比（記録 ÷ FEE）と決定係数（−F_x）\n")
    o(f"- 記録の −F_x：中央値 {np.median(y):.2f} kN（5/25/50/75/95%：{pct(y)}）。FEE の −F_x：中央値 {np.median(f):.2f} kN（{pct(f)}）。")
    o(f"- 比 記録 ÷ FEE（区切りごと）の 5/25/50/75/95%：{pct(ratio[ok])}。")
    ep_ratio = np.median(ratio, 1)
    o(f"- 1 本ごとの比の中央値の 5/25/50/75/95%：{pct(ep_ratio)}（本ごとの比の、本の間のばらつき：変動係数 {ep_ratio.std() / ep_ratio.mean():.3f}）。")
    o(f"- 1 本の中での比のばらつき（区切り 1〜12 の比の標準偏差 ÷ 平均）の中央値：{np.median(ratio.std(1) / ratio.mean(1)):.3f}。")
    o(f"- 決定係数（FEE をそのまま予測とする）：{r2(y, f):.3f}。相関係数：{np.corrcoef(y, f)[0, 1]:.3f}（相関の2乗 {np.corrcoef(y, f)[0, 1] ** 2:.3f}）。")
    y_ep, f_ep = fx.mean(1), hx.mean(1)
    o(f"- 1 本ごとの区切り 1〜12 の平均で：決定係数 {r2(y_ep, f_ep):.3f}、相関 {np.corrcoef(y_ep, f_ep)[0, 1]:.3f}。\n")

    # 共通の補正
    A_ = np.c_[f, np.ones_like(f)]
    (ca, cb), *_ = np.linalg.lstsq(A_, y, rcond=None)
    r2c = r2(y, ca * f + cb)
    vm = full["split"] == "val"
    dv = sub(full, vm)
    fxv = F.forces_from_npz(dv)[0].numpy()
    hxv = fee_x(dv)[0]
    r2cv = r2(fxv.ravel(), ca * hxv.ravel() + cb)
    (a0,), *_ = np.linalg.lstsq(f[:, None], y, rcond=None)
    o("## 全土質で共通の補正 −F_x ≈ a·F_FEE,x ＋ b\n")
    o(f"- 学習 240 本（区切りごと）で最小二乗：a = {ca:.4f}、b = {cb:.3f} kN、決定係数 {r2c:.3f}（検証 30 本に当てると {r2cv:.3f}）。")
    o(f"- b = 0 とした場合：a = {a0:.4f}、決定係数 {r2(y, a0 * f):.3f}。")
    res_c = y - (ca * f + cb)
    o(f"- 補正後の残差の RMS：{np.sqrt((res_c ** 2).mean()):.3f} kN（記録の標準偏差 {y.std():.3f} kN）。\n")

    # 傾向
    def corr(u, v):
        return float(np.corrcoef(u, v)[0, 1])

    def spear(u, v):
        ru, rv = np.argsort(np.argsort(u)), np.argsort(np.argsort(v))
        return corr(ru, rv)

    lr = np.log(ep_ratio)
    o("## ずれの傾向\n")
    o(f"- 1 本ごとの比（中央値）と c・φ：相関 c {corr(ep_ratio, c):+.3f}・φ {corr(ep_ratio, phi):+.3f}（順位相関 c {spear(ep_ratio, c):+.3f}・φ {spear(ep_ratio, phi):+.3f}）。")
    X = np.c_[np.ones_like(c), (c - 15e3) / 15e3, (phi - 37.5) / 12.5]
    coef, *_ = np.linalg.lstsq(X, lr, rcond=None)
    o(f"- log(比) を c・φ に直線で当てはめ（c・φ は範囲の中心 0・端 ±1 に規格化）：切片 {coef[0]:+.3f}（比 {math.exp(coef[0]):.3f}）、"
      f"c の係数 {coef[1]:+.3f}、φ の係数 {coef[2]:+.3f}、決定係数 {r2(lr, X @ coef):.3f}。")
    o(f"  - 端から端（規格化で 2）での比の変化：c で ×{math.exp(2 * coef[1]):.2f}、φ で ×{math.exp(2 * coef[2]):.2f}。")
    o("\n区切りごとの比（中央値）と Q の項の割合：\n")
    o("| 区切り | 距離 [m] | 記録 −F_x 中央値 [kN] | FEE −F_x 中央値 [kN] | 比の中央値 | 比の 25〜75% | Q の項の割合（中央値） | β*（中央値） |")
    o("|---|---|---|---|---|---|---|---|")
    edges = ds["bin_edges"]
    qshare = t["F_Q"] / t["F"]
    for k in range(12):
        r = ratio[:, k]
        o(f"| {k + 1} | {edges[k + 1]:.3f}〜{edges[k + 2]:.3f} | {np.median(fx[:, k]):.2f} | {np.median(hx[:, k]):.2f} | {np.median(r):.3f} | "
          f"{np.percentile(r, 25):.3f}〜{np.percentile(r, 75):.3f} | {np.median(qshare[:, k]):.2f} | {np.median(t['beta_deg'][:, k]):.1f}° |")
    o("")
    o("区切りごとの比と c・φ の相関（区切りの比と c、φ）：\n")
    o("| 区切り | " + " | ".join(str(k + 1) for k in range(12)) + " |")
    o("|---|" + "---|" * 12)
    o("| c | " + " | ".join(f"{corr(ratio[:, k], c):+.2f}" for k in range(12)) + " |")
    o("| φ | " + " | ".join(f"{corr(ratio[:, k], phi):+.2f}" for k in range(12)) + " |")

    # Q の項の割合
    o("\n## Q の項（Q·N_Q）が −F_x に占める割合\n")
    o(f"- 区切りごとの割合の 5/25/50/75/95%：{pct(qshare[ok])}。内訳の中央値：γ の項 {np.median((t['F_gamma'] / t['F'])[ok]):.2f}、"
      f"c の項 {np.median((t['F_c'] / t['F'])[ok]):.2f}、Q の項 {np.median(qshare[ok]):.2f}（−F_x への割合は F への割合と同じ）。")
    for lo, hi in ((0, 10e3), (10e3, 20e3), (20e3, 30.01e3)):
        m = (c >= lo) & (c < hi)
        o(f"  - c {lo / 1e3:.0f}〜{min(hi, 30e3) / 1e3:.0f} kPa（{m.sum()} 本）：Q の項の割合の中央値 {np.median(qshare[m]):.2f}、比の中央値 {np.median(ratio[m]):.3f}")
    for lo, hi in ((25, 33.3), (33.3, 41.7), (41.7, 50.01)):
        m = (phi >= lo) & (phi < hi)
        o(f"  - φ {lo:.1f}〜{min(hi, 50):.1f}°（{m.sum()} 本）：Q の項の割合の中央値 {np.median(qshare[m]):.2f}、比の中央値 {np.median(ratio[m]):.3f}")

    # δ を振った向き
    rec_dir = fz / fx
    o("\n## 参考：A の幾何で δ を振ったときの −F_z/−F_x（学習には使わない）\n")
    o(f"記録の −F_z/−F_x の中央値：{np.median(rec_dir):.3f}（5〜95% {pct(rec_dir, (5, 95))}）。FEE の向きは cot(α + δ) で、c・φ・Q によらない。"
      "−F_x の比は δ によって変わる（くさびの力の大きさが変わる）。\n")
    o("| δ [°] | FEE の −F_z/−F_x（中央値） | 記録との差 | −F_x の比（記録 ÷ FEE、中央値） | 解けない区切り |")
    o("|---|---|---|---|---|")
    sweep = []
    for dl in range(-20, 26, 5):
        h2, v2, _, _ = fee_x(ds, delta=float(dl))
        ok2 = np.isfinite(h2)
        dd = float(np.median((v2 / h2)[ok2]))
        rr = float(np.median((fx / h2)[ok2]))
        sweep.append(dict(delta=dl, dir=dd, ratio=rr, unsolved=int((~ok2).sum())))
        o(f"| {dl:+d} | {dd:+.3f} | {dd - np.median(rec_dir):+.3f} | {rr:.3f} | {(~ok2).sum()} |")
    am = float(np.median(g["alpha"].numpy()))
    need = 90 - math.degrees(math.atan(np.median(rec_dir))) - am
    o(f"\n- 記録の中央値に合う δ（α の中央値 {am:.2f}° で）：{need:+.1f}°。δ = {F.DELTA_DEG}° では {1 / math.tan(math.radians(am + F.DELTA_DEG)):+.3f}（わずかに上向き）。")

    # 1回目の4通り（参考）
    o("\n## 参考：1回目（停止）の換算 × 向きの4通り\n")
    o("| 取り方 | 中身 | 解ける区切り | FEE の −F_z/−F_x | −F_x の比 | −F_z の比 |")
    o("|---|---|---|---|---|---|")
    for name, conv, vs, desc in VARIANTS:
        h2, v2, _, _ = fee_x(ds, conv=conv, vsign=vs)
        ok2 = np.isfinite(h2)
        o(f"| {name} | {desc} | {ok2.sum()} / {ok2.size} | {np.median((v2 / h2)[ok2]):+.3f} | {np.median((fx / h2)[ok2]):.3g} | {np.median((fz / v2)[ok2]):.3g} |")

    md = "\n".join(L) + "\n"
    open(os.path.join(out_dir, "check_fee_t67.md"), "w").write(md)
    json.dump(dict(stop=stop, ratio_median=med, ratio_pct=list(np.percentile(ratio[ok], (5, 25, 50, 75, 95))), r2_raw=r2(y, f),
                   r2_ep=r2(y_ep, f_ep), corr=float(np.corrcoef(y, f)[0, 1]), common_a=float(ca), common_b=float(cb),
                   common_r2=r2c, common_r2_val=r2cv, ep_ratio_cv=float(ep_ratio.std() / ep_ratio.mean()),
                   logratio_coef=[float(x) for x in coef], logratio_r2=r2(lr, X @ coef),
                   corr_ratio_c=corr(ep_ratio, c), corr_ratio_phi=corr(ep_ratio, phi),
                   qshare_median=float(np.median(qshare[ok])), delta_sweep=sweep, delta_match=need,
                   rec_dir_median=float(np.median(rec_dir))),
              open(os.path.join(out_dir, "check_fee_t67.json"), "w"), ensure_ascii=False, indent=1)

    # 図：区切りごとの比（c・φ で色分け）
    import jpfont
    plt = jpfont.setup()
    fig, axs = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    rng = np.random.default_rng(0)
    xb = np.arange(1, 13)[None, :] + rng.uniform(-0.25, 0.25, ratio.shape)
    for ax, col, lab, cmap in ((axs[0], c / 1e3, "c [kPa]", "viridis"), (axs[1], phi, "φ [°]", "plasma")):
        sc = ax.scatter(xb, ratio, c=np.repeat(col[:, None], 12, 1), s=5, cmap=cmap, alpha=0.7, lw=0)
        ax.plot(np.arange(1, 13), np.median(ratio, 0), "k-o", ms=3, lw=1.2, label="中央値")
        ax.axhline(1, color="gray", lw=0.8, ls="--")
        ax.set_xlabel("区切り（0.625 m）")
        ax.set_xticks(np.arange(1, 13))
        fig.colorbar(sc, ax=ax, label=lab)
        ax.grid(alpha=0.3)
    axs[0].set_ylabel("−F_x の比（記録 ÷ FEE）")
    axs[0].legend(loc="upper left")
    fig.suptitle(f"FEE（A の幾何、δ = {F.DELTA_DEG}°）の −F_x への当てはまり（学習 240 本）")
    fig.tight_layout()
    fig.savefig(os.path.join(out_dir, "fig_t67_fee_ratio.png"), dpi=150)
    print(md)
    return 2 if stop else 0


if __name__ == "__main__":
    sys.exit(main())
