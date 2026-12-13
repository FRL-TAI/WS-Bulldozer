"""
T70 手順2〜5：AGX の力のモデルの検証（既存の記録 T66 の 300 本だけ。新しい収集・Unity の変更はしない）。

置き場所: analysis/pinn/check_agx_t70.py
使い方（WSL 側の仮想環境。ワークスペース直下で。先に build_qw_t69.py）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/check_agx_t70.py [--out data/pinn/t70]
決定：notes の decisions/2026-12-13_AGXの力のモデルを次に検証する.md

中身：
  A. 記録の力の内訳（F_pen・F_sep・F_def・F_con。BladeStatePublisher が AGX の API から取る4成分で、和が F_total）を、
     区切り（0.625 m）ごとに平均する（行の選び方は build_dataset.py と同じ）。
  B. 手順2：φ の帯（5° おき）ごとに、区切り 6〜12 の平均の力を c に直線で当てはめた傾き ∂F/∂c と、FEE（Q = Q_w、真の (c, φ)）の
     ∂F_FEE/∂c（自動微分、区切り 6〜12 の平均）を比べる。c の帯（6 kPa おき）ごとに φ についても同じ。力の内訳ごとにも出す。
  C. 手順3：刃の面の上に載る土（高さのグリッドの断面の ξ < −d·cot α の部分）の重さと、記録の −F_z の比。
  D. 手順4：刃の角度（記録の blade_alpha_deg の分布。シーンの設定は報告に書く）。
  E. 手順5【推】：式が分からないので、マニュアル・論文から読める仮説（φ_eff = φ + ψ_dilatancy、ψ = 12.99°）を FEE に入れたときの比。
出力：data/pinn/t70/check_agx_t70.md・.json、components.npz、図。
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "design"))
import check_fee_t68 as T68                      # noqa: E402
import fee as F                                  # noqa: E402

WS = T68.WS
G, RHO, SWELL = T68.G, T68.RHO, T68.SWELL
BIN, N_BIN, L_TASK = 0.625, 13, 0.625 * 13
COMP = ("total", "pen", "sep", "def", "con")
EXTRA = ("front_soil_mass", "front_dynamic_mass", "front_dead_load_fraction", "pile_volume_vis")
BINS = slice(6, 13)                              # 区切り 6〜12（dataset の区切り番号）
PSI_DIL = 12.988953                              # dirt_1 の dilatancyAngle（TerrainMaterial.asset）


def components(names):
    import check_t60 as t60
    files = T68.episode_files()
    out = {f"{c}_{a}": np.full((len(names), N_BIN), np.nan) for c in COMP for a in "xz"}
    out.update({e: np.full((len(names), N_BIN), np.nan) for e in EXTRA})
    for i, n in enumerate(names):
        df = pd.read_csv(files[str(n)][0])
        rows, _, _ = t60.select_rows(df, 0.12)
        rows = rows[rows["distance"] < L_TASK]
        k = np.floor(rows["distance"] / BIN).astype(int)
        for c in COMP:
            for a in "xz":
                m = (-rows[f"F_{c}_{a}"] / 1e3).groupby(k).mean()
                out[f"{c}_{a}"][i, m.index] = m.values
        for e in EXTRA:
            m = rows[e].groupby(k).mean()
            out[e][i, m.index] = m.values
    return out


def slope(x, y):
    A = np.c_[x, np.ones_like(x)]
    coef, res, *_ = np.linalg.lstsq(A, y, rcond=None)
    n = len(x)
    s2 = ((y - A @ coef) ** 2).sum() / max(n - 2, 1)
    se = np.sqrt(s2 / ((x - x.mean()) ** 2).sum())
    return coef[0], se


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/pinn/t70")
    a = ap.parse_args()
    out = os.path.join(WS, a.out)
    L, J = [], {}
    o = L.append
    o("# T70：AGX の力のモデルの検証（check_agx_t70.py の出力）\n")
    ds = dict(np.load(os.path.join(WS, "data/pinn/t67/dataset_fee.npz")))
    qw = np.load(os.path.join(WS, "data/pinn/t69/dataset_qw.npz"))
    names = ds["episode_name"]
    assert (qw["episode_name"] == names).all()
    c, phi = ds["y"][:, 0], ds["y"][:, 1]
    g = {k: v.numpy() for k, v in F.geom_from_npz(ds, bins=slice(0, 13)).items()}    # 区切り 0〜12
    fx_ds, fz_ds = (x.numpy() for x in F.forces_from_npz(ds, bins=slice(0, 13)))

    cache = os.path.join(out, "components.npz")
    if os.path.exists(cache):
        C = {k: v for k, v in np.load(cache).items() if k != "names"}
    else:
        C = components(names)
        np.savez(cache, names=names, **C)
    d_tot = np.nanmax(np.abs(C["total_x"][:, 1:] - fx_ds[:, 1:]))
    o(f"- 確かめ：内訳から作った −F_x（total）と dataset の Fx の差の最大 {d_tot:.2e} kN（区切り 1〜12）。")
    sum_x = C["pen_x"] + C["sep_x"] + C["def_x"] + C["con_x"]
    o(f"- 内訳の和と total の差の最大：{np.nanmax(np.abs(sum_x - C['total_x'])):.2e} kN。\n")

    # ---- A. 内訳の大きさ
    o("## A. 記録の力の内訳（区切り 6〜12、300 本、kN）\n")
    o("| 成分 | −F_x の中央値 | −F_x の割合（中央値） | −F_z の中央値 | c との相関（1 本の平均の −F_x） | φ との相関 |")
    o("|---|---|---|---|---|---|")
    epm = {k: np.nanmean(v[:, BINS], 1) for k, v in C.items()}
    J["components"] = {}
    for comp in COMP:
        x, z = epm[f"{comp}_x"], epm[f"{comp}_z"]
        sh = np.nanmedian(x / epm["total_x"])
        o(f"| {comp} | {np.median(x):.2f} | {sh:.2f} | {np.median(z):.2f} | {np.corrcoef(c, x)[0, 1]:+.2f} | {np.corrcoef(phi, x)[0, 1]:+.2f} |")
        J["components"][comp] = dict(x_med=float(np.median(x)), z_med=float(np.median(z)), share=float(sh),
                                     corr_c=float(np.corrcoef(c, x)[0, 1]), corr_phi=float(np.corrcoef(phi, x)[0, 1]))
    for e in EXTRA:
        o(f"- {e}：中央値 {np.median(epm[e]):.3g}、c との相関 {np.corrcoef(c, epm[e])[0, 1]:+.2f}、φ との相関 {np.corrcoef(phi, epm[e])[0, 1]:+.2f}")

    # ---- B. FEE の勾配（Q = Q_w）
    t = lambda x: torch.as_tensor(x, dtype=torch.float64)    # noqa: E731
    Qw = np.full((len(names), 13), np.nan)
    Qw[:, 1:] = qw["Q_w"]
    gb = {k: t(v[:, BINS]) for k, v in g.items()}
    ct = t(c[:, None]).requires_grad_(True)
    pt = t(phi[:, None]).requires_grad_(True)
    hx, _, terms = F.fee(gb["d"], gb["alpha"], gb["V"], ct, pt, gb["w"], Q=t(Qw[:, BINS]), terms=True)
    hxm = hx.mean(1)
    dc, dp = torch.autograd.grad(hxm.sum(), (ct, pt))
    dFc = dc.numpy()[:, 0] * 1e3        # kN / kPa
    dFp = dp.numpy()[:, 0]              # kN / deg
    fee_m = hxm.detach().numpy()
    ratio_ep = epm["total_x"] / fee_m
    o(f"\n- FEE（Q = Q_w、区切り 6〜12 の平均）：記録 ÷ FEE の中央値 {np.median(ratio_ep):.3f}。")

    o("\n## B. 手順2：c・φ の効き（区切り 6〜12 の平均の −F_x）\n")
    o("φ の帯ごとに c に直線で当てはめた傾き（kN/kPa、± 標準誤差）。FEE は帯の中の各点の ∂F_FEE,x/∂c（真の (c, φ)、Q = Q_w）の平均。\n")
    o("| φ の帯 | 本数 | 記録 total | pen | sep | def | con | FEE | 記録 ÷ FEE |")
    o("|---|---|---|---|---|---|---|---|---|")
    J["dFdc"] = []
    for lo in range(25, 50, 5):
        m = (phi >= lo) & (phi < lo + 5)
        row = [f"{lo}〜{lo + 5}°", str(m.sum())]
        sl = {}
        for comp in COMP:
            s, se = slope(c[m] / 1e3, epm[f"{comp}_x"][m])
            sl[comp] = s
            row.append(f"{s:.3f} ± {se:.3f}")
        fe = dFc[m].mean()
        row += [f"{fe:.3f}", f"{sl['total'] / fe:.2f}"]
        o("| " + " | ".join(row) + " |")
        J["dFdc"].append(dict(band=lo, n=int(m.sum()), **{k: float(v) for k, v in sl.items()}, fee=float(fe)))
    o("\nc の帯ごとに φ に直線で当てはめた傾き（kN/°）。\n")
    o("| c の帯 | 本数 | 記録 total | pen | sep | def | con | FEE | 記録 ÷ FEE |")
    o("|---|---|---|---|---|---|---|---|---|")
    J["dFdphi"] = []
    for lo in range(0, 30, 6):
        m = (c >= lo * 1e3) & (c < (lo + 6) * 1e3)
        row = [f"{lo}〜{lo + 6} kPa", str(m.sum())]
        sl = {}
        for comp in COMP:
            s, se = slope(phi[m], epm[f"{comp}_x"][m])
            sl[comp] = s
            row.append(f"{s:.3f} ± {se:.3f}")
        fe = dFp[m].mean()
        row += [f"{fe:.3f}", f"{sl['total'] / fe:.2f}"]
        o("| " + " | ".join(row) + " |")
        J["dFdphi"].append(dict(band=lo, n=int(m.sum()), **{k: float(v) for k, v in sl.items()}, fee=float(fe)))
    # 全体の重回帰（c, φ, c·φ）
    X = np.c_[np.ones_like(c), c / 1e3, phi - 37.5, (c / 1e3) * (phi - 37.5)]
    for lab, y in (("記録 total", epm["total_x"]), ("FEE", fee_m)):
        coef, *_ = np.linalg.lstsq(X, y, rcond=None)
        r2 = 1 - ((y - X @ coef) ** 2).sum() / ((y - y.mean()) ** 2).sum()
        o(f"- 重回帰 −F_x = a + b·c[kPa] + e·(φ−37.5°) + f·c·(φ−37.5°)（{lab}）：a {coef[0]:.2f}、b {coef[1]:.3f}、e {coef[2]:.3f}、f {coef[3]:.4f}、決定係数 {r2:.3f}")
        J[f"reg_{lab}"] = [float(x) for x in coef] + [float(r2)]
    o(f"- FEE の内訳（区切り 6〜12・300 本の中央値）：c の項 {np.median(terms['F_c'].detach().numpy()):.2f} kN、γ の項 {np.median(terms['F_gamma'].detach().numpy()):.2f}、"
      f"Q の項 {np.median(terms['F_Q'].detach().numpy()):.2f}（F、刃の面の合力）。")

    # ---- C. 刃の面の上の土の重さ
    o("\n## C. 手順3：刃の面の上に載る土の重さと −F_z（区切り 1〜12）\n")
    pr = np.load(os.path.join(WS, "data/pinn/t69/heightgrid_profiles.npz"))
    prof, back = pr["prof"][:, 1:13], pr["back"][:, 1:13]
    acot = g["d"][:, 1:] / np.tan(np.radians(g["alpha"][:, 1:]))
    Wtop = RHO / SWELL * G * T68.window_vol(prof, -back, -acot) / 1e3         # kN
    fz = C["total_z"][:, 1:]
    r = Wtop / fz
    o(f"- 刃の面の上の土の重さ W_top：中央値 {np.nanmedian(Wtop):.2f} kN（5〜95% {T68.pct(Wtop, (5, 95))}）。記録の −F_z：中央値 {np.nanmedian(fz):.2f} kN。")
    o(f"- W_top ÷ −F_z：中央値 {np.nanmedian(r):.2f}、5〜95% {T68.pct(r, (5, 95))}。")
    o("\n| 区切り | " + " | ".join(str(k) for k in range(1, 13)) + " |")
    o("|---|" + "---|" * 12)
    o("| W_top [kN] | " + " | ".join(f"{np.nanmedian(Wtop[:, k]):.2f}" for k in range(12)) + " |")
    o("| −F_z [kN] | " + " | ".join(f"{np.nanmedian(fz[:, k]):.2f}" for k in range(12)) + " |")
    for comp in COMP[1:]:
        o(f"| −F_z {comp} | " + " | ".join(f"{np.nanmedian(C[comp + '_z'][:, k + 1]):.2f}" for k in range(12)) + " |")
    o("| W_top ÷ −F_z | " + " | ".join(f"{np.nanmedian(r[:, k]):.2f}" for k in range(12)) + " |")
    we, fze = np.nanmean(Wtop[:, 5:], 1), np.nanmean(fz[:, 5:], 1)
    o(f"\n- 1 本ごと（区切り 6〜12 の平均）：W_top と c の相関 {np.corrcoef(we, c)[0, 1]:+.2f}・φ {np.corrcoef(we, phi)[0, 1]:+.2f}；"
      f"−F_z と c {np.corrcoef(fze, c)[0, 1]:+.2f}・φ {np.corrcoef(fze, phi)[0, 1]:+.2f}；W_top と −F_z の相関 {np.corrcoef(we, fze)[0, 1]:+.2f}；"
      f"−F_z − W_top の中央値 {np.median(fze - we):.2f} kN。")
    J["top"] = dict(W_med=float(np.nanmedian(Wtop)), fz_med=float(np.nanmedian(fz)), ratio_med=float(np.nanmedian(r)),
                    corr_W_fz=float(np.corrcoef(we, fze)[0, 1]))
    # −F_z の向き（成分ごと）
    o(f"- −F_z/−F_x（区切り 6〜12 の平均、中央値）：total {np.median(fze / epm['total_x']):+.2f}、"
      + "、".join(f"{comp} {np.nanmedian(epm[comp + '_z'] / epm[comp + '_x']):+.2f}" for comp in COMP[1:]) + "。")

    # ---- D. 刃の角度
    o("\n## D. 手順4：刃の角度（記録の blade_alpha_deg、区切り 1〜12）\n")
    al = g["alpha"][:, 1:]
    o(f"- 中央値 {np.median(al):.2f}°、5〜95% {T68.pct(al, (5, 95))}°。")

    # ---- E. 仮説：φ_eff = φ + ψ
    o("\n## E. 手順5【推】：くさびの摩擦角に dilatancy を足した FEE（φ_eff = φ + 12.99°）\n")
    gb1 = {k: t(v[:, 1:]) for k, v in g.items()}
    rows_e = []
    for lab, ph_add, cmul in (("FEE（Q_w）", 0.0, 1.0), ("φ_eff = φ + ψ（Q_w）", PSI_DIL, 1.0), ("c の項なし（Q_w）", 0.0, 0.0),
                              ("φ_eff、c の項なし（Q_w）", PSI_DIL, 0.0)):
        with torch.no_grad():
            h, _ = F.fee(gb1["d"], gb1["alpha"], gb1["V"], t(c[:, None] * cmul), t(phi[:, None] + ph_add), gb1["w"], Q=t(qw["Q_w"]))
        h = h.numpy()
        s = T68.ratio_summary(lab, fx_ds[:, 1:], h, c, phi)
        rows_e.append(s)
    o("| FEE の形 | 比の中央値 | 5〜95% | 1 本の比と c の相関 | φ の相関 | log(比) の c 係数 | φ 係数 | 決定係数 | 解けない区切り |")
    o("|---|---|---|---|---|---|---|---|---|")
    for s in rows_e:
        o(f"| {s['name']} | {s['med']:.3f} | {s['p5']:.2f}〜{s['p95']:.2f} | {s['corr_c']:+.2f} | {s['corr_phi']:+.2f} | "
          f"{s['lr_coef'][1]:+.3f} | {s['lr_coef'][2]:+.3f} | {s['lr_r2']:.2f} | {s['unsolved']} |")
    J["hyp"] = rows_e

    # ---- F. 貫入抵抗とくさびの成分の形
    o("\n## F. 貫入抵抗（pen）とくさびの成分（sep）の形\n")
    ck = c / 1e3
    dd, ww = np.nanmean(g["d"][:, BINS], 1), np.nanmean(g["w"][:, BINS], 1)

    def reg(y, cols, labs):
        X = np.c_[np.ones(len(y)), *cols]
        co, *_ = np.linalg.lstsq(X, y, rcond=None)
        r2 = 1 - ((y - X @ co) ** 2).sum() / ((y - y.mean()) ** 2).sum()
        return " ＋ ".join([f"{co[0]:.3f}"] + [f"{v:.4f}·{n}" for v, n in zip(co[1:], labs)]) + f"（決定係数 {r2:.4f}）"

    pen, sep = epm["pen_x"], epm["sep_x"]
    o(f"- −F_x,pen = {reg(pen, [ck, phi - 37.5], ['c[kPa]', '(φ−37.5°)'])}")
    o(f"- −F_x,pen = {reg(pen, [ck * ww * dd], ['c[kPa]·w·d'])}。c > 3 kPa での −F_x,pen ÷ (c·w·d) の中央値 {np.median((pen / (ck * ww * dd))[ck > 3]):.2f}。")
    o(f"- 力の向き（下向きの角度、atan(−F_z/−F_x) の中央値）：pen {np.degrees(np.arctan(np.median(epm['pen_z'] / pen))):.1f}°、"
      f"sep {np.degrees(np.arctan(np.median(epm['sep_z'] / sep))):.1f}°、total {np.degrees(np.arctan(np.median(epm['total_z'] / epm['total_x']))):.1f}°。")
    o(f"- −F_x,sep = {reg(sep, [ck, phi - 37.5], ['c[kPa]', '(φ−37.5°)'])}")
    o("\n| 区切り | " + " | ".join(str(k) for k in range(1, 13)) + " |")
    o("|---|" + "---|" * 12)
    sl_k, ic_k = [], []
    for k in range(1, 13):
        co, *_ = np.linalg.lstsq(np.c_[np.ones(len(ck)), ck], C["pen_x"][:, k], rcond=None)
        ic_k.append(co[0]), sl_k.append(co[1])
    o("| pen の c の傾き [kN/kPa] | " + " | ".join(f"{v:.3f}" for v in sl_k) + " |")
    o("| pen の切片 [kN] | " + " | ".join(f"{v:.2f}" for v in ic_k) + " |")
    with torch.no_grad():
        h0, _ = F.fee(gb["d"], gb["alpha"], gb["V"], t(np.zeros((len(c), 1))), t(phi[:, None]), gb["w"], Q=t(Qw[:, BINS]))
    h0 = h0.numpy().mean(1)
    rs = sep / h0
    lr = np.log(rs)
    X = np.c_[np.ones_like(c), (c - 15e3) / 15e3, (phi - 37.5) / 12.5]
    co, *_ = np.linalg.lstsq(X, lr, rcond=None)
    r2 = 1 - ((lr - X @ co) ** 2).sum() / ((lr - lr.mean()) ** 2).sum()
    o(f"\n- −F_x,sep ÷ c の項なしの FEE（Q_w、区切り 6〜12 の平均）：中央値 {np.median(rs):.2f}、c との相関 {np.corrcoef(rs, c)[0, 1]:+.2f}、"
      f"φ との相関 {np.corrcoef(rs, phi)[0, 1]:+.2f}。log(比) の c 係数 {co[1]:+.3f}・φ 係数 {co[2]:+.3f}（決定係数 {r2:.2f}）。")
    J["pen"] = dict(slope_by_bin=[float(v) for v in sl_k], icpt_by_bin=[float(v) for v in ic_k],
                    k_cwd_med=float(np.median((pen / (ck * ww * dd))[ck > 3])))
    J["sep_vs_fee_c0"] = dict(med=float(np.median(rs)), lr_coef=[float(v) for v in co], r2=float(r2))

    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "check_agx_t70.md"), "w").write("\n".join(L) + "\n")
    json.dump(J, open(os.path.join(out, "check_agx_t70.json"), "w"), ensure_ascii=False, indent=1)
    print("\n".join(L))

    # ---- 図：c の効き（φ の帯ごと）、成分ごと
    import jpfont
    plt = jpfont.setup()
    fig, axs = plt.subplots(1, 3, figsize=(14, 4.3))
    ax = axs[0]
    cols = plt.cm.viridis(np.linspace(0, 0.9, 5))
    for j, lo in enumerate(range(25, 50, 5)):
        m = (phi >= lo) & (phi < lo + 5)
        ax.scatter(c[m] / 1e3, epm["total_x"][m], s=10, color=cols[j], label=f"記録 φ {lo}〜{lo + 5}°")
        ax.scatter(c[m] / 1e3, fee_m[m], s=10, marker="x", color=cols[j], alpha=0.6)
    ax.set_xlabel("c [kPa]")
    ax.set_ylabel("−F_x [kN]（区切り 6〜12 の平均）")
    ax.set_title("記録（●）と FEE・Q_w（×）")
    ax.legend(fontsize=7)
    ax.grid(alpha=0.3)
    ax = axs[1]
    for comp, col in zip(COMP[1:], ("C0", "C1", "C2", "C3")):
        ax.scatter(c / 1e3, epm[f"{comp}_x"], s=8, color=col, label=comp)
    ax.set_xlabel("c [kPa]")
    ax.set_ylabel("−F_x の内訳 [kN]")
    ax.set_title("記録の内訳と c")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)
    ax = axs[2]
    for comp, col in zip(COMP[1:], ("C0", "C1", "C2", "C3")):
        ax.scatter(phi, epm[f"{comp}_x"], s=8, color=col, label=comp)
    ax.set_xlabel("φ [°]")
    ax.set_ylabel("−F_x の内訳 [kN]")
    ax.set_title("記録の内訳と φ")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_t70_effects.png"), dpi=150)
    fig, ax = plt.subplots(figsize=(6, 4.3))
    sc = ax.scatter(we, fze, c=c / 1e3, s=12, cmap="viridis")
    lim = [0, max(np.nanmax(we), np.nanmax(fze)) * 1.05]
    ax.plot(lim, lim, color="gray", ls="--", lw=0.8)
    ax.set_xlabel("刃の面の上の土の重さ W_top [kN]")
    ax.set_ylabel("記録の −F_z [kN]（下向きが正）")
    plt.colorbar(sc, label="c [kPa]")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_t70_top_weight.png"), dpi=150)


if __name__ == "__main__":
    main()
