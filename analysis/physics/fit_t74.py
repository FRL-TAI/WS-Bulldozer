"""
T74 手順2〜5：AGX 2.37.3.0 の F_pen・F_sep を、c と φ を含む候補式で説明できるかを確かめる。

置き場所: analysis/physics/fit_t74.py
使い方（WSL 側の仮想環境。ワークスペース直下で。先に analysis/pinn/check_agx_t70.py の出力 data/pinn/t70/components.npz が要る）:
  ~/frl/projects/pinn/.venv/bin/python analysis/physics/fit_t74.py
決定：notes の decisions/2026-12-14_cとφに効く物理式を調べAGXで検証するフェーズを設ける.md

データ：T66 の 300 本（12 cm・8.125 m）、区切り 1〜10（0.625 m）。係数は学習 240 本の本 × 区切りで最小二乗、検証 30・テスト 30 で評価。
(c, φ) は真値（c [kPa]、φ [°]）。φ_eff = φ + ψ、ψ = 12.99°（dirt_1 の dilatancyAngle。T66 では全 300 本で 0.2267 rad に固定、Editor.log の MaterialReadout）。

F_pen（記録の −F_x,pen）：
  (a)    a_pen·c·w·d + b_pen（T72 の基準）
  候補1  a0 + a1·c·g_m(φ')、g_m = m·Y/[2c(m + α_c)]、Y = 2c·cos φ'/(1 − sin φ')、α_c = (1 + sin φ')/(1 − sin φ')、m ∈ {1, 2}
  参考   候補1 の c·g_m に w·d を掛けた形（深さ・幅の効きを入れた場合）
F_sep（記録の −F_x,sep）：W = front_soil_mass·g（区切りの平均、kN。検証のための量で推論の入力にはしない）
  候補2  F0 + W·(k_t + k_φ·tan φ') [+ k_v·ρ·v²·A]、A = w·d、v は走行の速度の記録、ρ = 1,474 kg/m³
  候補3  F0 + s·W·sin(θ + φ')·sin(ρ_b + δ_t)/sin(ρ_b + δ_t + θ + φ')、θ = 90° − (φ' + β)/2、δ_t = atan μ_t（μ_t = 0.416667）、
         ρ_b は刃の角度の記録（blade_alpha_deg）。β は「刃と地表の角」で、β = ρ_b（eq_a）と β = 180° − ρ_b（eq_b）の両方。s は当てはめる係数。
  参考   F0 + k·W（φ なし）
判定：区切りごとの検証の決定係数 ≥ 0.8、かつ |log(記録 ÷ 式) の φ 係数| ≤ 0.15。F_pen はさらに、残差の φ への傾きの絶対値が (a) より小さく、
      区切りごとの検証の決定係数が (a) より下がらないこと。
log(比) の係数は analysis/pinn/check_phys_t71.lr_coef と同じ（1 本ごとの比〔区切り 1〜10 の中央値〕の log を 1・(c − 15)/15・(φ − 37.5)/12.5 に当てはめる、学習 240 本）。
残差の φ への傾き：1 本ごとの残差（区切り 1〜10 の平均、kN）を 1・(φ − 37.5)/12.5 に当てはめた傾き（学習 240 本、kN / 12.5°）。
向き（手順4）：F_pen は歯の向き（シーンの cutting direction、刃の座標で水平から 35.73° 上向き前方、弦は 72.12°）に沿う逆向きの力と比べる。
      F_sep は候補3 の形（刃の面への合力、水平 ∝ sin(ρ_b + δ_t)、鉛直 ∝ cos(ρ_b + δ_t)）と比べる。
出力：data/physics/t74/fit_t74.md・.json、図 fig_t74_resid_pen.png・fig_t74_resid_sep.png・fig_t74_ratio_seg.png。
"""
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(WS, "analysis/pinn"))
import check_phys_t71 as C71                      # noqa: E402
import jpfont                                       # noqa: E402

plt = jpfont.setup()

OUT = os.path.join(WS, "data/physics/t74")
NB = 10
G = 9.80665
RHO = 1474.0
PSI = math.degrees(0.2267)                          # 12.99°
MU_T = 0.416667
DELTA_T = math.degrees(math.atan(MU_T))             # 22.62°
TOOTH_DEG = 35.73                                   # 刃の座標での cutting direction の水平からの角（上向き前方）
CHORD_DEG = 72.12                                   # 刃の座標での弦（刃先→上端）の角（blade_alpha_deg に当たる）
RAD = math.pi / 180
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]


def load():
    D = C71.load()
    Cc = np.load(os.path.join(WS, "data/pinn/t70/components.npz"))
    ds = np.load(os.path.join(WS, "data/pinn/t66/dataset.npz"))
    assert (Cc["names"] == ds["episode_name"]).all()
    B = C71.B
    cols = ds["seq_cols"].tolist()
    D["W"] = Cc["front_soil_mass"][:, B] * G / 1e3
    D["v"] = ds["seq"][:, B, cols.index("speed")]
    D["pen_z"] = Cc["pen_z"][:, B]
    D["sep_z"] = Cc["sep_z"][:, B]
    D["fdm"] = Cc["front_dynamic_mass"][:, B]
    for k in ("d", "alpha", "w", "c", "phi", "pen", "sep", "W", "v", "pen_z", "sep_z", "fdm"):
        D[k] = D[k][:, :NB]
    return D


def g_m(phi_deg, m):
    s = np.sin(phi_deg * RAD)
    ac = (1 + s) / (1 - s)
    return m * np.cos(phi_deg * RAD) / ((1 - s) * (m + ac))      # = m·Y/[2c(m + α_c)]


def wedge(phi_p, rho_b, beta):
    th = 90.0 - (phi_p + beta) / 2
    num = np.sin((th + phi_p) * RAD) * np.sin((rho_b + DELTA_T) * RAD)
    den = np.sin((rho_b + DELTA_T + th + phi_p) * RAD)
    return np.where(den > 0, num / den, np.nan), th


def r2(y, f, rows):
    ok = rows & np.isfinite(y) & np.isfinite(f)
    return float(1 - ((y[ok] - f[ok]) ** 2).sum() / ((y[ok] - y[ok].mean()) ** 2).sum())


def evaluate(D, y, X, names, sp):
    """X: (300, NB, k) の説明変数。学習の本 × 区切りで最小二乗"""
    tr = sp == "train"
    TR = np.repeat(tr[:, None], NB, 1)
    m = TR & np.isfinite(y) & np.isfinite(X).all(-1)
    co, *_ = np.linalg.lstsq(X[m], y[m], rcond=None)
    f = X @ co
    R = {"coef": dict(zip(names, map(float, co))), "f": f}
    for s in ("train", "val", "test"):
        rows = np.repeat((sp == s)[:, None], NB, 1)
        R[f"r2_seg_{s}"] = r2(y, f, rows)
        ye, fe = y[:, 5:10].mean(1), f[:, 5:10].mean(1)
        R[f"r2_ep_{s}"] = r2(ye, fe, sp == s)
    lc, lr2 = C71.lr_coef(y, f, D["c_ep"], D["phi_ep"], tr)
    R["lr"], R["lr_r2"] = lc, lr2
    res = np.nanmean(y - f, 1)
    Xp = np.c_[np.ones(tr.sum()), (D["phi_ep"][tr] - 37.5) / 12.5]
    R["res_phi_slope"] = float(np.linalg.lstsq(Xp, res[tr], rcond=None)[0][1])
    R["res_ep"] = res
    R["ratio_seg"] = [float(np.nanmedian((y / f)[tr, j])) for j in range(NB)]
    return R


def main():
    os.makedirs(OUT, exist_ok=True)
    D = load()
    sp = D["split"]
    c, phi, w, d = D["c"], D["phi"], D["w"], D["d"]
    one = np.ones_like(c)
    L, J = [], {"pen": {}, "sep": {}}
    o = L.append
    o("# T74 手順2〜5：F_pen・F_sep の候補式の当てはめ（fit_t74.py の出力）\n")
    o(f"T66 の 300 本・区切り 1〜10。係数は学習 240 本の本 × 区切りで最小二乗。φ_eff = φ + {PSI:.2f}°、δ_t = atan {MU_T} = {DELTA_T:.2f}°。"
      "1 本ごとの決定係数は区切り 6〜10 の平均。log(比) の係数は c が (c − 15)/15 kPa、φ が (φ − 37.5)/12.5°。"
      "残差の φ への傾きは 1 本ごとの残差（区切り 1〜10 の平均）の (φ − 37.5)/12.5 への傾き [kN]。\n")

    # ---------------- F_pen
    pen = D["pen"]
    cands = {"(a) a_pen·c·w·d + b_pen": (np.stack([c * w * d, one], -1), ["a_pen", "b_pen"])}
    for mm in (1, 2):
        for eff in (False, True):
            pp = phi + (PSI if eff else 0)
            lab = f"候補1 m={mm}・{'φ_eff' if eff else 'φ'}"
            cands[lab] = (np.stack([one, c * g_m(pp, mm)], -1), ["a0", "a1"])
    for mm in (1, 2):
        for eff in (False, True):
            pp = phi + (PSI if eff else 0)
            cands[f"参考 m={mm}・{'φ_eff' if eff else 'φ'}・×w·d"] = (np.stack([one, c * w * d * g_m(pp, mm)], -1), ["a0", "a1"])
    P = {k: evaluate(D, pen, X, n, sp) for k, (X, n) in cands.items()}
    base = P["(a) a_pen·c·w·d + b_pen"]
    o("## F_pen（記録の −F_x,pen）\n")
    o("| 式 | 係数 | 区切りごと 学習 | 検証 | テスト | 1 本ごと 学習 | 検証 | テスト | log(比) c 係数 | φ 係数 | 残差の φ への傾き [kN] | 判定 |")
    o("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for k, R in P.items():
        ok = R["r2_seg_val"] >= 0.8 and abs(R["lr"][2]) <= 0.15
        if not k.startswith("(a)"):
            ok = ok and abs(R["res_phi_slope"]) < abs(base["res_phi_slope"]) and R["r2_seg_val"] >= base["r2_seg_val"]
        R["judge"] = "○" if ok else "×"
        cs = "、".join(f"{n} {v:.3f}" for n, v in R["coef"].items())
        o(f"| {k} | {cs} | {R['r2_seg_train']:.3f} | {R['r2_seg_val']:.3f} | {R['r2_seg_test']:.3f} | {R['r2_ep_train']:.3f} | "
          f"{R['r2_ep_val']:.3f} | {R['r2_ep_test']:.3f} | {R['lr'][1]:+.3f} | {R['lr'][2]:+.3f} | {R['res_phi_slope']:+.3f} | {R['judge']} |")
    g1 = [g_m(np.array([25.0, 50.0]) + e, mm) for mm in (1, 2) for e in (0, PSI)]
    o("\n- g_m は c によらず φ' だけで決まる。φ 25→50° で "
      + "、".join(f"{lab} {a:.3f}→{b:.3f}（×{b / a:.2f}）" for lab, (a, b) in zip(["m=1・φ", "m=1・φ_eff", "m=2・φ", "m=2・φ_eff"], g1)) + "。")
    o("- 判定の (a) の行は基準（φ 係数と検証の決定係数だけで判定）。候補は (a) より残差の φ への傾きが小さく、検証の決定係数が下がらないことも求める。")
    o("- 「参考 ×w·d」は決定の候補式にない形（比べるためだけ）。\n")
    J["pen"] = {k: {kk: vv for kk, vv in R.items() if kk not in ("f", "res_ep")} for k, R in P.items()}

    # ---------------- F_sep
    sep, W = D["sep"], D["W"]
    A = w * d
    kv = RHO * D["v"] ** 2 * A / 1e3
    S = {}
    S["参考 F0 + k·W（φ なし）"] = (np.stack([one, W], -1), ["F0", "k"])
    for eff in (False, True):
        pp = phi + (PSI if eff else 0)
        tg = np.tan(pp * RAD)
        tag = "φ_eff" if eff else "φ"
        S[f"候補2 {tag}・k_v なし"] = (np.stack([one, W, W * tg], -1), ["F0", "k_t", "k_φ"])
        S[f"候補2 {tag}・k_v あり"] = (np.stack([one, W, W * tg, kv], -1), ["F0", "k_t", "k_φ", "k_v"])
    th_med = {}
    for bm in ("eq_a", "eq_b"):
        for eff in (False, True):
            pp = phi + (PSI if eff else 0)
            beta = D["alpha"] if bm == "eq_a" else 180.0 - D["alpha"]
            h, th = wedge(pp, D["alpha"], beta)
            lab = f"候補3 β={'ρ_b' if bm == 'eq_a' else '180°−ρ_b'}・{'φ_eff' if eff else 'φ'}"
            S[lab] = (np.stack([one, W * h], -1), ["F0", "s"])
            th_med[lab] = (float(np.nanmedian(th)), int((~np.isfinite(h)).sum()),
                           float(np.nanmedian(h[phi[:, 0] < 30])), float(np.nanmedian(h[phi[:, 0] > 45])))
    Q = {k: evaluate(D, sep, X, n, sp) for k, (X, n) in S.items()}
    tr = sp == "train"
    o("## F_sep（記録の −F_x,sep、W = front_soil_mass·g）\n")
    o("| 式 | 係数 | 区切りごと 学習 | 検証 | テスト | 1 本ごと 学習 | 検証 | テスト | log(比) c 係数 | φ 係数 | 残差の φ への傾き [kN] | 区切り 1 の F0 の割合 | 判定 |")
    o("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for k, R in Q.items():
        ok = R["r2_seg_val"] >= 0.8 and abs(R["lr"][2]) <= 0.15
        R["judge"] = "○" if ok else "×"
        F0 = R["coef"]["F0"]
        R["F0_frac_seg1"] = float(F0 / np.nanmedian(R["f"][tr, 0]))
        cs = "、".join(f"{n} {v:.3f}" for n, v in R["coef"].items())
        o(f"| {k} | {cs} | {R['r2_seg_train']:.3f} | {R['r2_seg_val']:.3f} | {R['r2_seg_test']:.3f} | {R['r2_ep_train']:.3f} | "
          f"{R['r2_ep_val']:.3f} | {R['r2_ep_test']:.3f} | {R['lr'][1]:+.3f} | {R['lr'][2]:+.3f} | {R['res_phi_slope']:+.3f} | "
          f"{R['F0_frac_seg1']:.2f} | {R['judge']} |")
    o("\n- 単位：W・F0 は kN、k_t・k_φ・s は無次元、k_v は無次元（ρ·v²·A を kN にした量に掛ける）。")
    o(f"- 区切り 1 の記録の F_sep（学習の中央値）{np.nanmedian(sep[tr, 0]):.2f} kN、W {np.nanmedian(W[tr, 0]):.2f} kN、"
      f"区切り 6〜10 の W {np.nanmedian(W[tr, 5:10]):.2f} kN。「区切り 1 の F0 の割合」は F0 ÷ 区切り 1 の式の値（学習の中央値）。")
    o(f"- 速度 v は区切りの中央値 {np.nanmedian(D['v']):.3f} m/s（学習の本 × 区切りの 5〜95% 点 "
      f"{np.nanpercentile(D['v'][tr], 5):.3f}〜{np.nanpercentile(D['v'][tr], 95):.3f}）で、k_v·ρ·v²·A はほぼ定数（F0 と区別しにくい）。")
    for lab, (thm, nbad, hl, hh) in th_med.items():
        o(f"- {lab}：θ の中央値 {thm:.1f}°、解けない点 {nbad}、くさびの係数 h の中央値 φ < 30° {hl:.3f}・φ > 45° {hh:.3f}（×{hh / hl:.2f}）")
    o(f"- 参考：W の代わりに front_dynamic_mass を使う案は試していない（相関 {np.corrcoef(W[tr].ravel(), D['fdm'][tr].ravel())[0, 1]:.3f}）。\n")
    J["sep"] = {k: {kk: vv for kk, vv in R.items() if kk not in ("f", "res_ep")} for k, R in Q.items()}

    # ---------------- 向き（手順4）
    o("## 向き（手順4）\n")
    ang_pen = np.degrees(np.arctan2(D["pen_z"], pen))
    pred_pen = TOOTH_DEG + (CHORD_DEG - D["alpha"])
    o("区切りごとの学習の中央値。角は水平から下向きを正（記録は atan(−F_z ÷ −F_x) の成分ごと）。\n")
    o("| 区切り | ρ_b（刃の角度の記録）[°] | F_pen の記録の角 [°] | 歯の向きの逆の角 [°] | F_sep の記録の角 [°] | F_sep の −F_z/−F_x | cot(ρ_b + δ_t) | cot(ρ_b − δ_t) |")
    o("|---|---|---|---|---|---|---|---|")
    ang_sep = np.degrees(np.arctan2(D["sep_z"], sep))
    rz = D["sep_z"] / sep
    for j in range(NB):
        a = np.nanmedian(D["alpha"][tr, j])
        o(f"| {j + 1} | {a:.2f} | {np.nanmedian(ang_pen[tr, j]):.2f} | {np.nanmedian(pred_pen[tr, j]):.2f} | {np.nanmedian(ang_sep[tr, j]):.2f} | "
          f"{np.nanmedian(rz[tr, j]):+.3f} | {1 / math.tan((a + DELTA_T) * RAD):+.3f} | {1 / math.tan((a - DELTA_T) * RAD):+.3f} |")
    dp = (ang_pen - pred_pen)[tr]
    o(f"\n- F_pen：記録の角 − 歯の向きの逆の角 の中央値 {np.nanmedian(dp):+.2f}°（5〜95% 点 {np.nanpercentile(dp, 5):+.2f}〜{np.nanpercentile(dp, 95):+.2f}°）。"
      f"φ との相関 {np.corrcoef(np.nanmean(ang_pen, 1)[tr], D['phi_ep'][tr])[0, 1]:+.3f}、c との相関 {np.corrcoef(np.nanmean(ang_pen, 1)[tr], D['c_ep'][tr])[0, 1]:+.3f}（1 本ごとの平均の角）。")
    o(f"- F_sep：記録の −F_z/−F_x の中央値 {np.nanmedian(rz[tr]):+.3f}（角 {np.nanmedian(ang_sep[tr]):.1f}°）。φ との相関 "
      f"{np.corrcoef(np.nanmean(ang_sep, 1)[tr], D['phi_ep'][tr])[0, 1]:+.3f}、c との相関 {np.corrcoef(np.nanmean(ang_sep, 1)[tr], D['c_ep'][tr])[0, 1]:+.3f}。")
    J["dir"] = dict(pen_diff_med=float(np.nanmedian(dp)), pen_diff_p5=float(np.nanpercentile(dp, 5)), pen_diff_p95=float(np.nanpercentile(dp, 95)),
                    sep_ratio_med=float(np.nanmedian(rz[tr])), sep_ang_med=float(np.nanmedian(ang_sep[tr])))

    open(os.path.join(OUT, "fit_t74.md"), "w").write("\n".join(L) + "\n")
    json.dump(J, open(os.path.join(OUT, "fit_t74.json"), "w"), ensure_ascii=False, indent=1)

    # ---------------- 図
    def resid_fig(R, keys, fname, title):
        n = len(keys)
        nc = 3 if n > 4 else n
        nr = math.ceil(n / nc)
        fig, axs = plt.subplots(nr, nc, figsize=(3.6 * nc, 2.9 * nr), sharex=True, sharey=True, squeeze=False)
        for ax, k in zip(axs.flat, keys):
            r = R[k]
            ax.axhline(0, color="#999999", lw=1)
            ax.scatter(D["phi_ep"], r["res_ep"], s=9, color=COLORS[0], alpha=0.7, lw=0)
            ax.set_title(f"{k}\n傾き {r['res_phi_slope']:+.2f} kN/12.5°・検証 R² {r['r2_seg_val']:.2f}", fontsize=8.5)
            ax.grid(alpha=0.25, lw=0.5)
        for ax in axs.flat[n:]:
            ax.axis("off")
        for ax in axs[-1]:
            ax.set_xlabel("φ [°]")
        for ax in axs[:, 0]:
            ax.set_ylabel("残差 記録 − 式 [kN]")
        fig.suptitle(title, fontsize=10)
        fig.tight_layout()
        fig.savefig(os.path.join(OUT, fname), dpi=150)
        plt.close(fig)

    resid_fig(P, list(P.keys())[:5], "fig_t74_resid_pen.png", "F_pen：1 本ごとの残差（区切り 1〜10 の平均、300 本）と φ")
    resid_fig(Q, list(Q.keys()), "fig_t74_resid_sep.png", "F_sep：1 本ごとの残差（区切り 1〜10 の平均、300 本）と φ")

    fig, axs = plt.subplots(1, 3, figsize=(13, 3.8), sharey=True)
    x = np.arange(1, NB + 1)
    groups = [("F_pen", P, list(P.keys())[:5]),
              ("F_sep（φ・参考）", Q, [k for k in Q if "φ_eff" not in k]),
              ("F_sep（φ_eff）", Q, [k for k in Q if "φ_eff" in k])]
    for ax, (t, R, keys) in zip(axs, groups):
        ax.axhline(1, color="#999999", lw=1)
        for i, k in enumerate(keys):
            ax.plot(x, R[k]["ratio_seg"], color=COLORS[i], lw=2, marker="o", ms=4, label=k)
        ax.set_title(t, fontsize=10)
        ax.set_xlabel("区切り（0.625 m）")
        ax.set_xticks(x)
        ax.grid(alpha=0.25, lw=0.5)
        ax.legend(fontsize=7, frameon=False)
    axs[0].set_ylabel("記録 ÷ 式（学習 240 本の中央値）")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig_t74_ratio_seg.png"), dpi=150)
    plt.close(fig)
    print("\n".join(L))


if __name__ == "__main__":
    main()
