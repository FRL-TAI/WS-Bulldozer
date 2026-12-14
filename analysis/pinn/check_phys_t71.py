"""
T71 手順1・2：AGX に合わせた物理の項（phys_t71.py）が、記録の力の成分（T70 の components.npz）に合うかを確かめる。

置き場所: analysis/pinn/check_phys_t71.py
使い方（WSL 側の仮想環境。ワークスペース直下で。先に build_qw_t69.py・check_agx_t70.py）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/check_phys_t71.py
決定：notes の decisions/2026-12-14_AGXの力の分け方に合わせた物理の項でPINNを作る.md

- 係数は学習 240 本の区切り 1〜12（すべての区切りをまとめて）で最小二乗に当てはめ、検証 30 本でも決定係数を出す。
- 決定係数は区切りごとの値（本 × 区切り）で 1 − SSE/SST。
- log(比) の係数は check_fee_t68.ratio_summary と同じ：1 本ごとの比（記録 ÷ 式、区切りの中央値）の log を
  1・(c − 15 kPa)/15 kPa・(φ − 37.5°)/12.5° に当てはめる（学習 240 本）。
- 止める条件（目安）：合計の決定係数 < 0.8、または F_sep の log(比) の φ の係数の絶対値 > 0.15。
出力：data/pinn/t71/check_phys_t71.md・.json、phys_coef.json（学習で使う係数）、図。
"""
import json
import os
import sys

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fee as F                                  # noqa: E402
import phys_t71 as P                             # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT = os.path.join(WS, "data/pinn/t71")
B = slice(1, 13)


def load():
    ds = dict(np.load(os.path.join(WS, "data/pinn/t67/dataset_fee.npz")))
    qw = np.load(os.path.join(WS, "data/pinn/t69/dataset_qw.npz"))
    C = np.load(os.path.join(WS, "data/pinn/t70/components.npz"))
    assert (qw["episode_name"] == ds["episode_name"]).all() and (C["names"] == ds["episode_name"]).all()
    g = {k: v.numpy() for k, v in F.geom_from_npz(ds).items()}
    D = dict(d=g["d"], alpha=g["alpha"], w=g["w"], Q=qw["Q_w"], c=np.repeat(ds["y"][:, :1] / 1e3, 12, 1),
             phi=np.repeat(ds["y"][:, 1:], 12, 1), pen=C["pen_x"][:, B], sep=C["sep_x"][:, B], tot=C["total_x"][:, B],
             split=ds["split"].astype(str), c_ep=ds["y"][:, 0], phi_ep=ds["y"][:, 1])
    return D


def r2(y, f, m):
    ok = m & np.isfinite(y) & np.isfinite(f)
    return float(1 - ((y[ok] - f[ok]) ** 2).sum() / ((y[ok] - y[ok].mean()) ** 2).sum())


def lr_coef(y, f, c, phi, rows):
    ep = np.nanmedian(np.where(np.isfinite(f) & (f > 0), y / f, np.nan), 1)[rows]
    X = np.c_[np.ones(rows.sum()), (c[rows] - 15e3) / 15e3, (phi[rows] - 37.5) / 12.5]
    ok = np.isfinite(ep) & (ep > 0)
    lr = np.log(ep[ok])
    co, *_ = np.linalg.lstsq(X[ok], lr, rcond=None)
    r2_ = 1 - ((lr - X[ok] @ co) ** 2).sum() / ((lr - lr.mean()) ** 2).sum()
    return [float(v) for v in co], float(r2_)


def main():
    os.makedirs(OUT, exist_ok=True)
    D = load()
    tr = D["split"] == "train"
    va = D["split"] == "val"
    TR, VA = np.repeat(tr[:, None], 12, 1), np.repeat(va[:, None], 12, 1)
    B10 = np.zeros((1, 12), bool)
    B10[:, :10] = True
    L, J = [], {}
    o = L.append
    o("# T71 手順1：AGX に合わせた物理の項の確かめ（check_phys_t71.py の出力）\n")
    o("係数は学習 240 本・区切り 1〜12 で当てはめ。決定係数は本 × 区切り。log(比) は学習 240 本（c は (c − 15)/15 kPa、φ は (φ − 37.5)/12.5°）。\n")

    # ---- F_pen
    o("## F_pen（記録の −F_x,pen）\n")
    o("| 形 | 係数 | 決定係数 学習 | 検証 | log(比) の c 係数 | φ 係数 | log(比) の決定係数 |")
    o("|---|---|---|---|---|---|---|")
    cwd = D["c"] * D["w"] * D["d"]
    m = TR & np.isfinite(D["pen"]) & np.isfinite(cwd)
    (a_pen, b_pen), *_ = np.linalg.lstsq(np.c_[cwd[m], np.ones(m.sum())], D["pen"][m], rcond=None)
    fa = a_pen * cwd + b_pen
    shp = P.pen_b_shape(P.t(D["c"]), P.t(D["phi"]), P.t(D["w"]), P.t(D["d"])).numpy()
    mu_p = float((shp[m] * D["pen"][m]).sum() / (shp[m] ** 2).sum())
    fb = mu_p * shp
    J["pen"] = {}
    for lab, f, co in (("(a) a_pen·c·w·d + b_pen", fa, f"a_pen {a_pen:.3f}、b_pen {b_pen:.3f} kN"),
                       ("(b) μ_p·w·(½γd²K_p + 2c·d·√K_p)", fb, f"μ_p {mu_p:.4f}")):
        lc, lr2 = lr_coef(D["pen"], f, D["c_ep"], D["phi_ep"], tr)
        o(f"| {lab} | {co} | {r2(D['pen'], f, TR):.3f} | {r2(D['pen'], f, VA):.3f} | {lc[1]:+.3f} | {lc[2]:+.3f} | {lr2:.2f} |")
        J["pen"][lab[:3]] = dict(r2_train=r2(D["pen"], f, TR), r2_val=r2(D["pen"], f, VA), lr=lc, lr_r2=lr2)
    J["pen"]["(a)"].update(a_pen=float(a_pen), b_pen=float(b_pen))
    J["pen"]["(b)"].update(mu_p=mu_p)
    # (b) を φ だけで見た傾向：c が小さい本（c < 3 kPa）での比と φ
    o(f"\n- (b) の K_p は φ 25→50° で {math.tan(math.radians(57.5)) ** 2:.2f} → {math.tan(math.radians(70)) ** 2:.2f}（√K_p で "
      f"{math.tan(math.radians(57.5)):.2f} → {math.tan(math.radians(70)):.2f}、1.75 倍）。記録の F_pen は φ によらない（T70）。")

    # ---- F_sep
    o("\n## F_sep（記録の −F_x,sep、c = 0・c_a = 0 の FEE、Q = Q_w、δ = 22.62°）\n")
    o("| β | φ' | k_sep | β の中央値 [°] | 解けない点 | 決定係数 学習 | 検証 | log(比) の c 係数 | φ 係数 | log(比) の決定係数 |")
    o("|---|---|---|---|---|---|---|---|---|---|")
    J["sep"] = {}
    best = None
    for bm in ("min", "eq_a", "eq_b"):
        for eff in (False, True):
            sh = P.sep_shape(P.t(D["phi"]), P.t(D["d"]), P.t(D["alpha"]), P.t(D["w"]), P.t(D["Q"]), bm, eff).numpy()
            ms = TR & np.isfinite(D["sep"]) & np.isfinite(sh)
            k = float((sh[ms] * D["sep"][ms]).sum() / (sh[ms] ** 2).sum())
            f = k * sh
            if bm == "min":
                with torch.no_grad():
                    _, _, tm = F.fee(P.t(D["d"]), P.t(D["alpha"]), P.t(np.zeros_like(D["d"])), P.t(np.zeros_like(D["d"])),
                                     P.t(D["phi"] + (P.PSI_DIL if eff else 0)), P.t(D["w"]), Q=P.t(D["Q"]), terms=True)
                bmed = float(np.nanmedian(tm["beta_deg"].numpy()))
            else:
                bmed = float(np.nanmedian(P.beta_deg(D["phi"], D["alpha"], bm, eff)))
            nbad = int((~np.isfinite(sh)).sum())
            lc, lr2 = lr_coef(D["sep"], f, D["c_ep"], D["phi_ep"], tr)
            key = f"{bm}_{'eff' if eff else 'phi'}"
            rt, rv = r2(D["sep"], f, TR), r2(D["sep"], f, VA)
            o(f"| {bm} | {'φ + 12.99°' if eff else 'φ'} | {k:.3f} | {bmed:.1f} | {nbad} | {rt:.3f} | {rv:.3f} | {lc[1]:+.3f} | {lc[2]:+.3f} | {lr2:.2f} |")
            J["sep"][key] = dict(k_sep=k, beta_med=bmed, unsolved=nbad, r2_train=rt, r2_val=rv, lr=lc, lr_r2=lr2)
            score = rt - (0 if abs(lc[2]) <= 0.15 else 1)
            if best is None or score > best[0]:
                best = (score, key, k, bm, eff, f)
    _, bkey, k_sep, bm, eff, fsep = best
    o(f"\n- 選んだ F_sep：**{bkey}**（止める条件の φ 係数 ≤ 0.15 を満たすもののうち、学習の決定係数が最大。満たすものがなければ決定係数が最大）。")

    # ---- 合計
    o("\n## 合計：F_pen (a) ＋ 選んだ F_sep（記録の −F_x）\n")
    ftot = fa + fsep
    o("| 区切り | 決定係数 学習 | 検証 | 残差の RMS 学習 [kN] |")
    o("|---|---|---|---|")
    J["total"] = {}
    for lab, bm_ in (("1〜12", np.ones((1, 12), bool)), ("1〜10", B10)):
        rt, rv = r2(D["tot"], ftot, TR & bm_), r2(D["tot"], ftot, VA & bm_)
        ok = TR & bm_ & np.isfinite(ftot) & np.isfinite(D["tot"])
        rms = float(np.sqrt(((D["tot"] - ftot)[ok] ** 2).mean()))
        o(f"| {lab} | {rt:.3f} | {rv:.3f} | {rms:.2f} |")
        J["total"][lab] = dict(r2_train=rt, r2_val=rv, rms_train=rms)
    lc, lr2 = lr_coef(D["tot"], ftot, D["c_ep"], D["phi_ep"], tr)
    o(f"\n- 合計の log(比) の c 係数 {lc[1]:+.3f}・φ 係数 {lc[2]:+.3f}（決定係数 {lr2:.2f}）。参考：FEE（Q_w）は −0.444・−0.321（T70）。")
    J["total"]["lr"] = lc
    # 区切りごとの比
    ratio_k = np.nanmedian(np.where(TR, D["tot"] / ftot, np.nan), 0)
    o("- 区切りごとの比（記録 ÷ 式、学習の中央値）：" + "、".join(f"{k + 1}:{v:.2f}" for k, v in enumerate(ratio_k)))
    J["total"]["ratio_by_bin"] = ratio_k.tolist()

    # ---- 止める条件
    r2tot = J["total"]["1〜12"]["r2_train"]
    phic = J["sep"][bkey]["lr"][2]
    stop = (r2tot < 0.8) or (abs(phic) > 0.15)
    o(f"\n## 止める条件\n- 合計の決定係数（学習、区切り 1〜12）{r2tot:.3f}（< 0.8 で止める）、F_sep の log(比) の φ 係数 {phic:+.3f}（|·| > 0.15 で止める）"
      f" → **{'当たった（学習しない）' if stop else '当たらない（学習に進む）'}**。")
    J["stop"] = bool(stop)

    # ---- 微分できることの確かめ
    o("\n## 勾配の確かめ（PyTorch の自動微分と中心差分、学習の最初の 5 本 × 区切り 1〜12 の和）\n")
    ii = np.where(tr)[0][:5]
    gg = {kk: P.t(D[kk][ii]) for kk in ("d", "alpha", "w", "Q")}

    def total(cc, pp):
        fp = P.pen_a(cc, gg["w"], gg["d"], a_pen, b_pen)
        fs = k_sep * P.sep_shape(pp, gg["d"], gg["alpha"], gg["w"], gg["Q"], bm, eff)
        return (fp + fs).sum()

    c0 = P.t(D["c"][ii]).requires_grad_(True)
    p0 = P.t(D["phi"][ii]).requires_grad_(True)
    total(c0, p0).backward()
    gc, gp = c0.grad.sum().item(), p0.grad.sum().item()
    h = 1e-4
    with torch.no_grad():
        nc = (total(c0 + h, p0) - total(c0 - h, p0)).item() / (2 * h)
        nphi = (total(c0, p0 + h) - total(c0, p0 - h)).item() / (2 * h)
    o(f"- ∂/∂c：自動微分 {gc:.4f}・差分 {nc:.4f} kN/kPa；∂/∂φ：自動微分 {gp:.4f}・差分 {nphi:.4f} kN/°"
      f"（β は {'格子探索で止めるので差分とずれうる' if bm == 'min' else '式で φ に連動し、勾配に入る'}）。")
    J["grad"] = dict(auto_c=gc, num_c=nc, auto_phi=gp, num_phi=nphi)

    coef = dict(a_pen=float(a_pen), b_pen=float(b_pen), k_sep=k_sep, beta_mode=bm, use_eff=bool(eff), sep_key=bkey, mu_p=mu_p)
    json.dump(coef, open(os.path.join(OUT, "phys_coef.json"), "w"), indent=1)
    J["coef"] = coef
    json.dump(J, open(os.path.join(OUT, "check_phys_t71.json"), "w"), indent=1, ensure_ascii=False)
    open(os.path.join(OUT, "check_phys_t71.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    fig(D, fa, fb, fsep, ftot, tr, bkey)


def fig(D, fa, fb, fsep, ftot, tr, bkey):
    import jpfont
    plt = jpfont.setup()
    fig, ax = plt.subplots(1, 3, figsize=(15, 4.8))
    sel = ~tr
    for a_, y, fs, ttl in ((ax[0], D["pen"], ((fa, "(a) a·c·w·d + b"), (fb, "(b) 受働土圧（φ で変わる）")), "F_pen"),
                           (ax[1], D["sep"], ((fsep, bkey),), "F_sep"),
                           (ax[2], D["tot"], ((ftot, "F_pen (a) ＋ F_sep"),), "合計 −F_x")):
        for (f, lab), col in zip(fs, ("#1f77b4", "#d62728")):
            a_.scatter(f[tr].ravel(), y[tr].ravel(), s=3, alpha=0.25, color=col, label=f"{lab}（学習）")
            a_.scatter(f[sel].ravel(), y[sel].ravel(), s=6, alpha=0.6, color=col, marker="x", label=f"{lab}（検証・テスト）")
        lim = [0, np.nanmax(y) * 1.05]
        a_.plot(lim, lim, "k--", lw=1)
        a_.set_xlabel("式 [kN]")
        a_.set_ylabel("記録 [kN]")
        a_.set_title(ttl)
        a_.legend(fontsize=7)
    fig.suptitle("T71：物理の項と記録の力の成分（区切り 1〜12、本 × 区切り）")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig_t71_phys_fit.png"), dpi=130)
    # φ・c に対する比
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    rp = np.nanmedian(D["pen"] / fa, 1)
    rs = np.nanmedian(D["sep"] / fsep, 1)
    for a_, x, lab in ((ax[0], D["c_ep"] / 1e3, "c [kPa]"), (ax[1], D["phi_ep"], "φ [°]")):
        a_.scatter(x, rp, s=8, label="F_pen：記録 ÷ (a)")
        a_.scatter(x, rs, s=8, label=f"F_sep：記録 ÷ {bkey}")
        a_.axhline(1, color="k", lw=0.8)
        a_.set_xlabel(lab)
        a_.set_ylabel("比（1 本ごと、区切りの中央値）")
        a_.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig_t71_phys_ratio.png"), dpi=130)


import math                                      # noqa: E402

if __name__ == "__main__":
    main()
