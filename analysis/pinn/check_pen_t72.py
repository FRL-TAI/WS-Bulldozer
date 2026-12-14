"""
T72 手順1・2：記録の F_pen を教師にする項（L_pen）の確かめ。

置き場所: analysis/pinn/check_pen_t72.py
使い方（WSL 側の仮想環境。ワークスペース直下で。先に check_agx_t70.py）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/check_pen_t72.py
決定：notes の decisions/2026-12-14_T71の未解決の扱いとF_penの記録を物理の項の教師にする.md

- F_pen の式：a_pen·c·w·d + b_pen（c [kPa]、w・d [m]、区切りごとの刃先の深さの記録。phys_t71.pen_a）。
- a_pen・b_pen は学習 240 本の区切り 1〜10（本 × 区切り）で最小二乗に当てはめる。T71 の区切り 1〜12 の値と並べる。
- 決定係数：区切りごとの値（本 × 区切り 1〜10）と、1 本ごとの平均（区切り 6〜10）。
- log(比) の係数：check_phys_t71.lr_coef と同じ（1 本ごとの比〔区切り 1〜10 の中央値〕の log を 1・(c − 15)/15・(φ − 37.5)/12.5 に当てはめる、学習 240 本）。
- σ_pen：学習 240 本の区切り 1〜10 の記録の F_pen の標準偏差。
- L_pen = mean_{本, 区切り 1〜10}[(F_pen,記録 − (a_pen·ĉ·w·d + b_pen))/σ_pen]²。ĉ（規格化、c/30 kPa）に対する勾配を自動微分と中心差分で比べる。
- 止める条件（目安）：区切りごとの検証の決定係数 < 0.75、または log(比) の φ 係数の絶対値 > 0.15。
出力：data/pinn/t72/check_pen_t72.md・.json、pen_coef.json（学習で使う係数）、図。
"""
import json
import os
import sys

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_phys_t71 as C71                    # noqa: E402
import phys_t71 as P                             # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT = os.path.join(WS, "data/pinn/t72")
NB = 10                                          # 区切り 1〜10（読み込んだ 12 列の先頭 10 列）
T71_COEF = os.path.join(WS, "data/pinn/t71/phys_coef.json")


def r2(y, f):
    ok = np.isfinite(y) & np.isfinite(f)
    y, f = y[ok], f[ok]
    return float(1 - ((y - f) ** 2).sum() / ((y - y.mean()) ** 2).sum())


def main():
    os.makedirs(OUT, exist_ok=True)
    D = C71.load()                               # 列は区切り 1〜12
    sp = D["split"]
    cwd = (D["c"] * D["w"] * D["d"])[:, :NB]
    pen = D["pen"][:, :NB]
    tr, va, te = sp == "train", sp == "val", sp == "test"
    m = np.isfinite(cwd[tr]) & np.isfinite(pen[tr])
    (a_pen, b_pen), *_ = np.linalg.lstsq(np.c_[cwd[tr][m], np.ones(m.sum())], pen[tr][m], rcond=None)
    sigma = float(np.nanstd(pen[tr]))
    c71 = json.load(open(T71_COEF))
    L, J = [], {}
    o = L.append
    o("# T72 手順1：F_pen の項の確かめ（check_pen_t72.py の出力）\n")
    o("式は a_pen·c·w·d + b_pen（c [kPa]、d は区切りごとの刃先の深さの記録）。係数は学習 240 本の区切り 1〜10 で当てはめた。"
      "log(比) の変数は c が (c − 15)/15 kPa、φ が (φ − 37.5)/12.5°（学習 240 本、比は区切り 1〜10 の中央値）。\n")
    o(f"- σ_pen（学習 240 本・区切り 1〜10 の記録の F_pen の標準偏差）：{sigma:.3f} kN")
    o(f"- NaN の点：c·w·d {int((~np.isfinite(cwd)).sum())}、F_pen {int((~np.isfinite(pen)).sum())}\n")
    o("| 係数 | a_pen | b_pen [kN] | 区切りごと 学習 | 検証 | テスト | 1 本ごとの平均（区切り 6〜10）学習 | 検証 | テスト | log(比) の c 係数 | φ 係数 | log(比) の決定係数 |")
    o("|---|---|---|---|---|---|---|---|---|---|---|---|")
    rows = (("区切り 1〜10 で当てはめ（T72）", a_pen, b_pen), ("区切り 1〜12 で当てはめ（T71）", c71["a_pen"], c71["b_pen"]))
    J["fits"] = {}
    for lab, a, b in rows:
        f = a * cwd + b
        rk = [r2(pen[s], f[s]) for s in (tr, va, te)]
        re = [r2(pen[s][:, 5:NB].mean(1), f[s][:, 5:NB].mean(1)) for s in (tr, va, te)]
        lc, lr2 = C71.lr_coef(pen, f, D["c_ep"], D["phi_ep"], tr)
        o(f"| {lab} | {a:.3f} | {b:.3f} | {rk[0]:.3f} | {rk[1]:.3f} | {rk[2]:.3f} | {re[0]:.3f} | {re[1]:.3f} | {re[2]:.3f} | "
          f"{lc[1]:+.3f} | {lc[2]:+.3f} | {lr2:.2f} |")
        J["fits"][lab] = dict(a_pen=float(a), b_pen=float(b), r2_bin=rk, r2_ep610=re, lr=lc, lr_r2=lr2)
    f = a_pen * cwd + b_pen
    J["fit"] = J["fits"][rows[0][0]]

    # 区切りごとの比、c の帯ごとの比
    rk = np.nanmedian(pen[tr] / f[tr], 0)
    o("\n- 区切りごとの比（記録 ÷ 式、学習の中央値）：" + "、".join(f"{k + 1}:{v:.2f}" for k, v in enumerate(rk)))
    rep = np.nanmedian(pen / f, 1)
    cb = [(0, 5), (5, 10), (10, 20), (20, 30.01)]
    o("- 1 本ごとの比（区切り 1〜10 の中央値）の c の帯ごとの中央値（学習）：" +
      "、".join(f"{lo}〜{hi:g} kPa {np.median(rep[tr & (D['c_ep'] / 1e3 >= lo) & (D['c_ep'] / 1e3 < hi)]):.2f}" for lo, hi in cb))
    J["ratio_by_bin"] = rk.tolist()
    J["ratio_by_c_band"] = {f"{lo}-{hi:g}": float(np.median(rep[tr & (D['c_ep'] / 1e3 >= lo) & (D['c_ep'] / 1e3 < hi)])) for lo, hi in cb}

    # 止める条件
    rv, phic = J["fit"]["r2_bin"][1], J["fit"]["lr"][2]
    stop = (rv < 0.75) or (abs(phic) > 0.15)
    o(f"\n## 止める条件\n- 区切りごとの検証の決定係数 {rv:.3f}（< 0.75 で止める）、log(比) の φ 係数 {phic:+.3f}（|·| > 0.15 で止める）"
      f" → **{'当たった（学習しない）' if stop else '当たらない（学習に進む）'}**。")
    J["stop"] = bool(stop)

    # 勾配の確かめ：L_pen の ĉ（規格化）に対する勾配
    ii = np.where(tr)[0][:8]
    th = torch.as_tensor(D["c_ep"][ii] / 30e3 * 0.9 + 0.03).requires_grad_(True)
    w_, d_ = P.t(D["w"][ii, :NB]), P.t(D["d"][ii, :NB])
    y_ = P.t(pen[ii])

    def lpen(thc):
        fp = P.pen_a(thc[:, None] * 30.0, w_, d_, a_pen, b_pen)
        return (((y_ - fp) / sigma) ** 2).mean()

    lpen(th).backward()
    ga = th.grad.numpy().copy()
    h = 1e-6
    gn = np.zeros_like(ga)
    with torch.no_grad():
        for k in range(len(ii)):
            e = torch.zeros_like(th)
            e[k] = h
            gn[k] = (lpen(th + e) - lpen(th - e)).item() / (2 * h)
    rel = float(np.max(np.abs(ga - gn)) / np.max(np.abs(gn)))
    o(f"\n## 勾配の確かめ（L_pen の ĉ に対する勾配、学習の最初の 8 本、ĉ は真値から少しずらした値）\n")
    o("| 本 | 自動微分 | 中心差分 |")
    o("|---|---|---|")
    for k in range(len(ii)):
        o(f"| {k} | {ga[k]:+.6f} | {gn[k]:+.6f} |")
    o(f"\n- 最大の相対差 {rel:.2e}。")
    J["grad"] = dict(auto=ga.tolist(), num=gn.tolist(), max_rel=rel)

    coef = dict(a_pen=float(a_pen), b_pen=float(b_pen), sigma_pen=sigma, bins="1-10", a_pen_t71=c71["a_pen"], b_pen_t71=c71["b_pen"])
    json.dump(coef, open(os.path.join(OUT, "pen_coef.json"), "w"), indent=1)
    J["coef"] = coef
    json.dump(J, open(os.path.join(OUT, "check_pen_t72.json"), "w"), indent=1, ensure_ascii=False)
    open(os.path.join(OUT, "check_pen_t72.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    fig(D, pen, f, rep, tr)


def fig(D, pen, f, rep, tr):
    import jpfont
    plt = jpfont.setup()
    fg, ax = plt.subplots(1, 3, figsize=(15, 4.6))
    sel = ~tr
    ax[0].scatter(f[tr].ravel(), pen[tr].ravel(), s=3, alpha=0.25, color="#1f77b4", label="学習（本 × 区切り 1〜10）")
    ax[0].scatter(f[sel].ravel(), pen[sel].ravel(), s=6, alpha=0.6, color="#d62728", marker="x", label="検証・テスト")
    lim = [0, np.nanmax(pen) * 1.05]
    ax[0].plot(lim, lim, "k--", lw=1)
    ax[0].set_xlabel("式 a_pen·c·w·d + b_pen [kN]")
    ax[0].set_ylabel("記録の F_pen [kN]")
    ax[0].set_title("F_pen：記録と式（区切り 1〜10）")
    ax[0].legend(fontsize=8)
    for a_, x, lab in ((ax[1], D["c_ep"] / 1e3, "c [kPa]"), (ax[2], D["phi_ep"], "φ [°]")):
        a_.scatter(x[tr], rep[tr], s=10, color="#1f77b4", label="学習")
        a_.scatter(x[sel], rep[sel], s=14, color="#d62728", marker="x", label="検証・テスト")
        a_.axhline(1, color="k", lw=0.8)
        a_.set_xlabel(lab)
        a_.set_ylabel("記録 ÷ 式（1 本ごと、区切り 1〜10 の中央値）")
        a_.legend(fontsize=8)
    ax[1].set_title("比と c")
    ax[2].set_title("比と φ")
    fg.tight_layout()
    fg.savefig(os.path.join(OUT, "fig_t72_pen_fit.png"), dpi=130)


if __name__ == "__main__":
    main()
