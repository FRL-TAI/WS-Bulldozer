"""
T68：FEE の実装の検証（fee.py を学習から切り離して確かめる）。

置き場所: analysis/pinn/check_fee_t68.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/check_fee_t68.py [--out data/pinn/t68]
決定：notes の decisions/2026-12-13_T67の未解決の扱いとFEEの実装の検証.md

手順（NEXT.md の T68）：
  2. 解析解（ランキン・クーロン・上載圧）と fee_ref.py・fee.py の比較（T1〜T4）
  3. 学習 240 本 × 区切り 1〜12 での fee.py と fee_ref.py の突き合わせ、自動微分と中心差分の比較（30 点）
  4. 3 本の区切り 6 の入力の計算表
  5. 幾何と力の向きの図（fig_t68_geometry.png）と、記録の向きとの比較
  6. Q の定義：くさびの上面の長さ L_w と、L_w の範囲の荷重 Q_w（高さのグリッドから）で計算し直した比
fee.py・data/pinn/t66・data/pinn/t67 は変えない（読むだけ）。
出力：data/pinn/t68/check_fee_t68.md・check_fee_t68.json・図、heightgrid_profiles.npz（グリッドから作った区切りごとの断面）。
"""
import argparse
import glob
import json
import math
import os
import sys

import numpy as np
import pandas as pd
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "design"))
import fee as F                                  # noqa: E402
import fee_ref as R                              # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
G = 9.81
RHO, SWELL, DELTA = F.RHO, F.SWELL, F.DELTA_DEG
GAMMA = RHO * G
BIN, N_BIN, L_TASK = 0.625, 13, 0.625 * 13
HALF_W = 1.48                                   # pile_volume_vis の横の範囲（BladeStatePublisher の pileHalfWidth）
XI = np.arange(-1.0, 3.0 + 1e-9, 0.01)          # 刃先からの前後の距離 [m]（断面の刻み）
DXI = 0.01
PILE_FRONT = 2.0                                # pile_volume_vis の前の端（刃先の前 2 m）


def pct(x, ps=(5, 25, 50, 75, 95)):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return " / ".join(f"{v:.3g}" for v in np.percentile(x, ps))


def rel(a, b):
    return np.abs(np.asarray(a, float) / np.asarray(b, float) - 1)


def fee_py(d, alpha, V, c, phi, w, delta=DELTA, rho=RHO, s=SWELL, beta_fixed=None):
    """fee.py を呼ぶ（beta_fixed [deg] を与えると、格子をその1点にして β を固定する）"""
    old = F.BETA_GRID
    if beta_fixed is not None:
        F.BETA_GRID = torch.tensor([float(beta_fixed)], dtype=torch.float64)
    try:
        hx, vz, t = F.fee(d, alpha, V, c, phi, w, delta_deg=delta, rho=rho, s=s, terms=True)
    finally:
        F.BETA_GRID = old
    return {k: v.detach().numpy() for k, v in t.items()} | dict(mFx=hx.detach().numpy())


# ---------------------------------------------------------------- 手順2
def analytic_tests(L):
    o = L.append
    d, w = 0.12, 1.0
    rows, ok_all = [], True
    o("## 手順2：解析解との比較（w = 1 m、d = 0.12 m）\n")
    o("許容：fee_ref.py は相対誤差 1e-4、fee.py は 1e-2（β の格子 0.25° の分）。fee.py は γ = ρg と Q = (ρ/s)·g·V を ρ・s・V から作るので、"
      "γ = 0 は ρ = 0、T4 の「γ = 0 で Q だけ」は ρ = 1e-9・s = ρ/(q·w·L/(gV))・V = 1 m³ として渡した（γ は 1e-8 N/m³ で無視できる）。\n")
    o("| 場合 | φ [°] | 条件 | 解析解 F [N] | fee_ref.py | 相対誤差 | fee.py | 相対誤差 | β*：解析 / ref / fee.py [°] | 合否（ref / fee.py） |")
    o("|---|---|---|---|---|---|---|---|---|---|")
    C, Qp = 10e3, 5e3
    for case in ("T1", "T2", "T3a", "T3b", "T4"):
        for ph in (25, 35, 45, 50):
            kp = R.rankine_kp(ph)
            bstar = 45 - ph / 2
            if case == "T1":
                cond, an = "α 90・δ 0・c 0・Q 0", GAMMA * d * d * kp / 2 * w
                r = R.fee_ref(d, 90, 0, ph, w, GAMMA, 0)
                f = fee_py(d, 90, 0.0, 0.0, ph, w, delta=0)
            elif case == "T2":
                cond, an = f"α 90・δ 0・γ 0・Q 0・c {C / 1e3:.0f} kPa", 2 * C * d * math.sqrt(kp) * w
                r = R.fee_ref(d, 90, C, ph, w, 0.0, 0)
                f = fee_py(d, 90, 0.0, C, ph, w, delta=0, rho=0.0)
            elif case in ("T3a", "T3b"):
                dl = 10 if case == "T3a" else 20
                cond, an = f"α 90・δ {dl}・c 0・Q 0（クーロン）", R.coulomb_kp(ph, dl) * GAMMA * d * d / 2 * w
                r = R.fee_ref(d, 90, 0, ph, w, GAMMA, dl)
                f = fee_py(d, 90, 0.0, 0.0, ph, w, delta=dl)
                # クーロンの破壊面の角度（解析）：数値で求めた β* を載せる（下の注）
                bstar = math.nan
            else:
                cond, an = f"α 90・δ 0・c 0・γ 0・q {Qp / 1e3:.0f} kPa", Qp * d * kp * w
                r = R.fee_ref(d, 90, 0, ph, w, 0.0, 0, q=Qp)
                # fee.py は全量 Q しか受け取らない：Q を β*（解析）でのくさびの上面の荷重 q·w·d·cot β* に換算して渡す
                Qfix = Qp * w * d / math.tan(math.radians(bstar))
                rho_t = 1e-9
                f = fee_py(d, 90, 1.0, 0.0, ph, w, delta=0, rho=rho_t, s=rho_t * G / Qfix)
            fP = float(f["F"]) * 1e3
            er, ef = abs(r["P"] / an - 1), abs(fP / an - 1)
            okr, okf = er < 1e-4, ef < 1e-2
            ok_all &= okr
            rows.append(dict(case=case, phi=ph, an=an, ref=r["P"], fee=fP, err_ref=er, err_fee=ef,
                             beta_an=bstar, beta_ref=r["beta_deg"], beta_fee=float(f["beta_deg"]), ok_ref=okr, ok_fee=okf))
            o(f"| {case} | {ph} | {cond} | {an:.1f} | {r['P']:.1f} | {er:.1e} | {fP:.1f} | {ef:.1e} | "
              f"{bstar:.2f} / {r['beta_deg']:.2f} / {float(f['beta_deg']):.2f} | {'○' if okr else '×'} / {'○' if okf else '×'} |")
    # T4：fee.py の β を β* に固定した場合（式そのものの確かめ）
    o("\nT4 の補足（Q を β* での上面の荷重に換算して固定値で渡す場合）：\n")
    o("| φ [°] | 解析解 q·d·Kp [N] | fee.py（β を最小化） | 相対誤差 | fee.py の β* [°] | fee.py（β を解析の β* に固定） | 相対誤差 | fee_ref.py（同じ固定の Q、β を最小化） |")
    o("|---|---|---|---|---|---|---|---|")
    for ph in (25, 35, 45, 50):
        kp, bstar = R.rankine_kp(ph), 45 - ph / 2
        an = Qp * d * kp * w
        Qfix = Qp * w * d / math.tan(math.radians(bstar))
        s_ = 1e-9 * G / Qfix
        f1 = fee_py(d, 90, 1.0, 0.0, ph, w, delta=0, rho=1e-9, s=s_)
        f2 = fee_py(d, 90, 1.0, 0.0, ph, w, delta=0, rho=1e-9, s=s_, beta_fixed=bstar)
        r2 = R.fee_ref(d, 90, 0, ph, w, 0.0, 0, Q=Qfix)
        o(f"| {ph} | {an:.1f} | {float(f1['F']) * 1e3:.1f} | {abs(float(f1['F']) * 1e3 / an - 1):.2f} | {float(f1['beta_deg']):.2f} | "
          f"{float(f2['F']) * 1e3:.1f} | {abs(float(f2['F']) * 1e3 / an - 1):.1e} | {r2['P']:.1f}（β* {r2['beta_deg']:.2f}°） |")
    return rows, ok_all


# ---------------------------------------------------------------- データ
def load_ds():
    full = dict(np.load(os.path.join(WS, "data/pinn/t67/dataset_fee.npz"), allow_pickle=False))
    tr = full["split"] == "train"
    n = len(full["split"])
    ds = {k: (v[tr] if isinstance(v, np.ndarray) and v.ndim and v.shape[0] == n else v) for k, v in full.items()}
    g = {k: v.numpy() for k, v in F.geom_from_npz(ds).items()}
    fx, fz = (x.numpy() for x in F.forces_from_npz(ds))
    return ds, g, fx, fz


def ref_grid(g, c, phi, Q=None, q=None, delta=DELTA):
    """(N, 12) の各区切りで fee_ref を回す。Q・q は (N, 12) または None"""
    N, K = g["d"].shape
    out = {k: np.full((N, K), np.nan) for k in ("P", "mFx", "mFz", "beta_deg", "L", "P_gamma", "P_c", "P_Q")}
    for i in range(N):
        for k in range(K):
            r = R.fee_ref(g["d"][i, k], g["alpha"][i, k], c[i], phi[i], g["w"][i, k], GAMMA, delta,
                          Q=0.0 if Q is None else Q[i, k], q=0.0 if q is None else q[i, k])
            for key in out:
                out[key][i, k] = r.get(key, np.nan)
    return out


# ---------------------------------------------------------------- 高さのグリッド
def episode_files():
    run = sorted(glob.glob(os.path.join(WS, "data/pinn/t66/prod/run_*")))[0]
    m = {}
    for p in glob.glob(os.path.join(run, "ep*_heightgrid.csv")):
        name = os.path.basename(p)[7:-len("_heightgrid.csv")]
        m[name] = (p[:-len("_heightgrid.csv")] + ".csv", p)
    return m


def grid_profiles(names):
    """区切りごとの、刃先からの距離 ξ に対する断面 p(ξ) = ∫_{±1.48 m} max(h_vis − h_vis,0, 0) dy [m²] の平均。

    行合わせ：グリッドの最初の記録と CSV の最初の lowering の行の時刻をそろえ（docs/bull_ope/README.md §3.4）、
    各記録の時刻に最も近い CSV の行が select_rows で使う行なら、その行の distance で区切りを決める。
    """
    import check_t60 as t60
    files = episode_files()
    prof = np.full((len(names), N_BIN, len(XI)), np.nan)
    nsnap = np.zeros((len(names), N_BIN), int)
    back = np.full((len(names), N_BIN), np.nan)
    yf = np.linspace(-HALF_W, HALF_W, 297)
    for i, name in enumerate(names):
        csv, hg = files[str(name)]
        df = pd.read_csv(csv)
        rows, _, _ = t60.select_rows(df, 0.12)
        sel = set(rows.index[rows["distance"] < L_TASK])
        g = pd.read_csv(hg)
        ts = np.sort(g["sim_time"].unique())
        t0c = float(df.loc[df["phase"] == "lowering", "sim_time"].iloc[0])
        base = g[g["sim_time"] == ts[0]].pivot(index="x", columns="y", values="h_vis")
        xs, ys = base.index.values, base.columns.values
        st = df["sim_time"].values
        for t in ts:
            snap = g[g["sim_time"] == t]
            tc = t - ts[0] + t0c
            j = int(np.clip(np.searchsorted(st, tc), 0, len(st) - 1))
            if j > 0 and abs(st[j - 1] - tc) < abs(st[j] - tc):
                j -= 1
            idx = df.index[j]
            if idx not in sel:
                continue
            b = int(df.at[idx, "distance"] // BIN)
            H = snap.pivot(index="x", columns="y", values="h_vis").reindex(index=xs, columns=ys).values
            dh = np.clip(H - base.values, 0, None)
            ey = float(snap["edge_y"].iloc[0])
            col = np.array([np.trapezoid(np.interp(yf + ey, ys, dh[r]), yf) for r in range(len(xs))])
            ex = float(snap["edge_x"].iloc[0])
            p = np.interp(XI + ex, xs, col)
            if nsnap[i, b] == 0:
                prof[i, b] = 0
            prof[i, b] += p
            nsnap[i, b] += 1
        prof[i] /= np.maximum(nsnap[i], 1)[:, None]
        k = (rows["distance"] // BIN).astype(int)
        for bb, v in rows.groupby(k)["pile_back_offset"].mean().items():
            if bb < N_BIN:
                back[i, bb] = v
    prof[nsnap == 0] = np.nan
    return prof, nsnap, back


def window_vol(prof, a, b):
    """断面 prof (..., XI) を ξ ∈ [a, b] で積分（a・b は prof の先頭の形に放送）"""
    a, b = np.asarray(a)[..., None], np.asarray(b)[..., None]
    m = (XI >= a) & (XI < b)
    return np.nansum(np.where(m, prof, 0), -1) * DXI


# ---------------------------------------------------------------- 比の要約
def ratio_summary(name, fx, pred, c, phi, qshare=None):
    ok = np.isfinite(pred)
    ratio = fx / pred
    epr = np.nanmedian(ratio, 1)
    X = np.c_[np.ones_like(c), (c - 15e3) / 15e3, (phi - 37.5) / 12.5]
    lr = np.log(epr)
    coef, *_ = np.linalg.lstsq(X, lr, rcond=None)
    r2 = 1 - ((lr - X @ coef) ** 2).sum() / ((lr - lr.mean()) ** 2).sum()
    y, f = fx[ok], pred[ok]
    A = np.c_[f, np.ones_like(f)]
    (ca, cb), *_ = np.linalg.lstsq(A, y, rcond=None)
    r2c = 1 - ((y - ca * f - cb) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    return dict(name=name, med=float(np.median(ratio[ok])), p5=float(np.percentile(ratio[ok], 5)),
                p95=float(np.percentile(ratio[ok], 95)), corr_c=float(np.corrcoef(epr, c)[0, 1]),
                corr_phi=float(np.corrcoef(epr, phi)[0, 1]), lr_coef=[float(x) for x in coef], lr_r2=float(r2),
                common_r2=float(r2c), ep_cv=float(epr.std() / epr.mean()), unsolved=int((~ok).sum()),
                qshare=None if qshare is None else float(np.nanmedian(qshare)))


# ---------------------------------------------------------------- 図
def fig_geometry(path, alpha=71.6, beta=16.2, delta=DELTA, d=0.12, rec_dir=0.59):
    import jpfont
    plt = jpfont.setup()
    a, b, dl = map(math.radians, (alpha, beta, delta))
    fig, ax = plt.subplots(figsize=(9, 5.2))
    top = np.array([-1.08 * math.cos(a), 1.08 * math.sin(a)])
    ax.plot([-0.6, 0], [d, d], color="#8a6", lw=1, ls=":")
    ax.plot([0, 1.2], [d, d], color="#8a6", lw=2, label="元の地表（z = d）")
    ax.plot([-0.6, 0], [0, 0], color="#a86", lw=2, label="削った後の地面")
    ax.plot([0, top[0]], [0, top[1]], color="k", lw=3, label="刃の面（刃先→上端の弦、blade_alpha_deg）")
    xs = d / math.tan(b)
    wedge = np.array([[0, 0], [xs, d], [-d / math.tan(a), d]])
    ax.fill(wedge[:, 0], wedge[:, 1], color="#fc8", alpha=0.7, label="くさび（McKyes）")
    ax.plot([0, xs], [0, d], color="r", lw=1.5, label=f"破壊面（β* ≈ {beta:.1f}°）")
    ax.annotate("", xy=(-d / math.tan(a), d + 0.06), xytext=(xs, d + 0.06), arrowprops=dict(arrowstyle="<->", color="#c60"))
    ax.text(xs / 2 - 0.05, d + 0.075, f"L_w = d(cot α + cot β) ≈ {d * (1 / math.tan(a) + 1 / math.tan(b)):.2f} m", color="#c60", fontsize=9)
    # 角度の弧
    th = np.linspace(math.pi - a, math.pi, 30)
    ax.plot(0.15 * np.cos(th), 0.15 * np.sin(th), "k-", lw=0.8)
    ax.text(-0.2, 0.05, f"α ≈ {alpha:.1f}°", fontsize=9)
    th = np.linspace(0, b, 20)
    ax.plot(0.25 * np.cos(th), 0.25 * np.sin(th), "r-", lw=0.8)
    ax.text(0.27, 0.02, "β", color="r", fontsize=9)
    # 刃の面の法線・摩擦（土に働く向き）
    mid = 0.35 * np.array([-math.cos(a), math.sin(a)])
    nb = np.array([math.sin(a), math.cos(a)])
    tb = np.array([-math.cos(a), math.sin(a)])
    kw = dict(width=0.004, angles="xy", scale_units="xy", scale=1)
    ax.quiver(*mid, *(0.25 * nb), color="b", **kw)
    ax.text(*(mid + 0.27 * nb + [0.0, 0.01]), "n_b（刃→土の法線）", color="b", fontsize=8)
    ax.quiver(*mid, *(-0.15 * tb), color="g", **kw)
    ax.text(0.0, 0.30, "↙ 土にかかる摩擦（緑。土は刃の面を上へ滑る）", color="g", fontsize=8)
    ax.quiver(*mid, *(0.12 * tb), color="gray", **kw)
    ax.text(*(mid + 0.13 * tb + [-0.33, 0.0]), "土の相対速度", color="gray", fontsize=8)
    # 排土板が受ける力
    P = -0.35 * np.array([math.sin(a + dl), math.cos(a + dl)])
    ax.quiver(-0.25, 0.55, *P, color="m", **kw)
    ax.text(-0.69, 0.70, f"排土板が受ける力（FEE）\n−P(sin(α+δ), cos(α+δ))：−F_z/−F_x = cot(α+δ) = {1 / math.tan(a + dl):+.2f}",
            color="m", fontsize=8)
    Pr = -0.35 * np.array([1, rec_dir]) / math.hypot(1, rec_dir)
    ax.quiver(-0.25, 0.55, *Pr, color="c", **kw)
    ax.text(-0.62, 0.30, f"記録の向き（中央値 −F_z/−F_x = +{rec_dir:.2f}）", color="c", fontsize=8)
    ax.set_xlabel("x：前方 [m]（刃先が原点）")
    ax.set_ylabel("z：上方 [m]")
    ax.set_aspect("equal")
    ax.set_xlim(-0.7, 1.25)
    ax.set_ylim(-0.08, 1.1)
    ax.grid(alpha=0.3)
    ax.legend(loc="upper right", fontsize=8)
    ax.set_title("刃の面・くさび・破壊面と力の向き（A の幾何、δ = 22.62°）")
    fig.tight_layout()
    fig.savefig(path, dpi=150)


def fig_ratio(path, variants, fx, c, phi):
    import jpfont
    plt = jpfont.setup()
    fig, axs = plt.subplots(1, 2, figsize=(11, 4.2))
    names = list(variants)
    data = [np.nanmedian(fx / variants[n], 1) for n in names]
    axs[0].boxplot(data, vert=True, showfliers=False)
    axs[0].set_xticks(range(1, len(names) + 1), names, rotation=20, fontsize=8)
    axs[0].axhline(1, color="gray", ls="--", lw=0.8)
    axs[0].set_ylabel("1 本ごとの比の中央値（記録 ÷ FEE、−F_x）")
    axs[0].grid(alpha=0.3)
    for n, col in zip(names[:3], ("k", "C0", "C3")):
        axs[1].scatter(c / 1e3, np.nanmedian(fx / variants[n], 1), s=6, color=col, label=n, alpha=0.7)
    axs[1].set_xlabel("c [kPa]")
    axs[1].set_ylabel("1 本ごとの比の中央値（対数）")
    axs[1].set_yscale("log")
    axs[1].axhline(1, color="gray", ls="--", lw=0.8)
    axs[1].legend(fontsize=8)
    axs[1].grid(alpha=0.3)
    fig.suptitle("Q の定義を変えたときの −F_x の比（学習 240 本 × 区切り 1〜12）")
    fig.tight_layout()
    fig.savefig(path, dpi=150)


# ---------------------------------------------------------------- 本体
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/pinn/t68")
    a = ap.parse_args()
    out = os.path.join(WS, a.out)
    os.makedirs(out, exist_ok=True)
    L = []
    o = L.append
    J = {}
    o("# T68：FEE の実装の検証（check_fee_t68.py の出力）\n")

    rows, ok = analytic_tests(L)
    J["analytic"] = rows
    if not ok:
        o("\n**止める条件：fee_ref.py が解析解に合わない。**")
        open(os.path.join(out, "check_fee_t68.md"), "w").write("\n".join(L) + "\n")
        return 2

    # ---- 手順3
    ds, g, fx, fz = load_ds()
    c, phi = ds["y"][:, 0], ds["y"][:, 1]
    Q = RHO / SWELL * G * g["V"]
    fp = fee_py(g["d"], g["alpha"], g["V"], c[:, None], phi[:, None], g["w"])
    rf = ref_grid(g, c, phi, Q=Q)
    rF, rX = rel(fp["F"] * 1e3, rf["P"]), rel(fp["mFx"] * 1e3, rf["mFx"])
    dB = np.abs(fp["beta_deg"] - rf["beta_deg"])
    o("\n## 手順3：fee.py と参照実装の突き合わせ（学習 240 本 × 区切り 1〜12、真の (c, φ)、今の Q）\n")
    o(f"| 量 | 最大 | 95% 点 | 中央値 |\n|---|---|---|---|")
    o(f"| F の相対差 | {rF.max():.2e} | {np.percentile(rF, 95):.2e} | {np.median(rF):.2e} |")
    o(f"| −F_x の相対差 | {rX.max():.2e} | {np.percentile(rX, 95):.2e} | {np.median(rX):.2e} |")
    o(f"| β* の差 [°] | {dB.max():.3f} | {np.percentile(dB, 95):.3f} | {np.median(dB):.3f} |")
    J["match"] = dict(F_max=float(rF.max()), F_95=float(np.percentile(rF, 95)), Fx_max=float(rX.max()),
                      Fx_95=float(np.percentile(rX, 95)), beta_max=float(dB.max()), beta_95=float(np.percentile(dB, 95)))
    # 勾配
    rng = np.random.default_rng(68)
    pts = [(int(i), int(k)) for i, k in zip(rng.integers(0, len(c), 30), rng.integers(0, 12, 30))]
    ii, kk = np.array([p[0] for p in pts]), np.array([p[1] for p in pts])
    ct = torch.tensor(c[ii], dtype=torch.float64, requires_grad=True)
    pt = torch.tensor(phi[ii], dtype=torch.float64, requires_grad=True)
    t = lambda x: torch.tensor(x[ii, kk], dtype=torch.float64)    # noqa: E731
    _, _, tt = F.fee(t(g["d"]), t(g["alpha"]), t(g["V"]), ct, pt, t(g["w"]), terms=True)
    tt["F"].sum().backward()
    gc, gp = ct.grad.numpy() * 1e3, pt.grad.numpy() * 1e3          # [N/Pa]、[N/deg]
    hc, hp = 10.0, 0.01
    nc, npf = np.zeros(30), np.zeros(30)
    for j, (i, k) in enumerate(pts):
        f_ = lambda cc, pp: R.fee_ref(g["d"][i, k], g["alpha"][i, k], cc, pp, g["w"][i, k], GAMMA, DELTA, Q=Q[i, k])["P"]  # noqa: E731
        nc[j] = (f_(c[i] + hc, phi[i]) - f_(c[i] - hc, phi[i])) / (2 * hc)
        npf[j] = (f_(c[i], phi[i] + hp) - f_(c[i], phi[i] - hp)) / (2 * hp)
    egc, egp = rel(gc, nc), rel(gp, npf)
    o(f"\n自動微分（fee.py、β* で勾配を止める）と参照実装の中心差分（β を最小化し直す。h_c = {hc} Pa、h_φ = {hp}°）、30 点：\n")
    o("| 量 | 中央値（参照） | 相対差の最大 | 相対差の中央値 |\n|---|---|---|---|")
    o(f"| ∂F/∂c [N/Pa] | {np.median(nc):.4f} | {egc.max():.2e} | {np.median(egc):.2e} |")
    o(f"| ∂F/∂φ [N/°] | {np.median(npf):.1f} | {egp.max():.2e} | {np.median(egp):.2e} |")
    J["grad"] = dict(c_max=float(egc.max()), c_med=float(np.median(egc)), phi_max=float(egp.max()), phi_med=float(np.median(egp)))

    # ---- 手順4：計算表
    zc, zp = c / 30e3, (phi - 25) / 25
    picks = [("c・φ が小さい", int(np.argmin(zc + zp))),
             ("dirt_1 に近い", int(np.argmin(((c - 2.1e3) / 30e3) ** 2 + ((phi - 39.98) / 25) ** 2))),
             ("c・φ が大きい", int(np.argmax(zc + zp)))]
    k6 = 5                                     # 区切り 6（geom の列は区切り 1〜12）
    o("\n## 手順4：入力の計算表（区切り 6：3.75〜4.375 m）\n")
    hdr = "| 量 | 単位 | " + " | ".join(f"{n}（{ds['episode_name'][i]}）" for n, i in picks) + " |"
    o(hdr)
    o("|---|---|" + "---|" * len(picks))
    cells = []
    for _, i in picks:
        r = R.fee_ref(g["d"][i, k6], g["alpha"][i, k6], c[i], phi[i], g["w"][i, k6], GAMMA, DELTA, Q=Q[i, k6])
        fpi = fee_py(g["d"][i, k6], g["alpha"][i, k6], g["V"][i, k6], c[i], phi[i], g["w"][i, k6])
        d_, w_ = g["d"][i, k6], g["w"][i, k6]
        cells.append(dict(d=d_, w=w_, alpha=g["alpha"][i, k6], V=g["V"][i, k6], Q=Q[i, k6], c=c[i], phi=phi[i],
                          Ng=r["P_gamma"] / (w_ * GAMMA * d_ ** 2), Nc=r["P_c"] / (w_ * c[i] * d_) if c[i] > 0 else math.nan,
                          NQ=r["P_Q"] / Q[i, k6], Pg=r["P_gamma"], Pc=r["P_c"], PQ=r["P_Q"], P=r["P"], mFx=r["mFx"],
                          beta=r["beta_deg"], L=r["L"], feeF=float(fpi["F"]) * 1e3, feeX=float(fpi["mFx"]) * 1e3,
                          feeB=float(fpi["beta_deg"]), rec=fx[i, k6] * 1e3, recz=fz[i, k6] * 1e3))
    lines = [("d（`depth`、刃先の実際の深さ）", "m", "d", "{:.4f}"), ("w（`blade_width`）", "m", "w", "{:.3f}"),
             ("α（`blade_alpha_deg`）", "°", "alpha", "{:.2f}"), ("δ", "°", None, f"{DELTA}"), ("ρ", "kg/m³", None, f"{RHO:.0f}"),
             ("s", "—", None, f"{SWELL}"), ("V（`pile_volume_vis`）", "m³", "V", "{:.3f}"), ("Q = (ρ/s)·g·V", "N", "Q", "{:.0f}"),
             ("c", "Pa", "c", "{:.0f}"), ("φ", "rad（°）", "phi", None),
             ("β*（参照 / fee.py）", "°", "beta", None), ("くさびの上面 L_w", "m", "L", "{:.3f}"),
             ("N_γ = P_γ/(wγd²)", "—", "Ng", "{:.3f}"), ("N_c = P_c/(wcd)", "—", "Nc", "{:.3f}"), ("N_Q = P_Q/Q", "—", "NQ", "{:.3f}"),
             ("γ の項 P_γ", "N（割合）", "Pg", "frac"), ("c の項 P_c", "N（割合）", "Pc", "frac"), ("Q の項 P_Q", "N（割合）", "PQ", "frac"),
             ("F（参照 / fee.py）", "N", "P", None), ("−F_x（参照 / fee.py）", "N", "mFx", None), ("記録の −F_x", "N", "rec", "{:.0f}"),
             ("比 記録 ÷ FEE（−F_x）", "—", "ratio", None), ("記録の −F_z", "N", "recz", "{:.0f}")]
    for lab, un, key, fmt in lines:
        vals = []
        for cl in cells:
            if key is None:
                vals.append(fmt)
            elif key == "phi":
                vals.append(f"{math.radians(cl['phi']):.4f}（{cl['phi']:.2f}°）")
            elif key == "beta":
                vals.append(f"{cl['beta']:.2f} / {cl['feeB']:.2f}")
            elif key == "P":
                vals.append(f"{cl['P']:.0f} / {cl['feeF']:.0f}")
            elif key == "mFx":
                vals.append(f"{cl['mFx']:.0f} / {cl['feeX']:.0f}")
            elif key == "ratio":
                vals.append(f"{cl['rec'] / cl['mFx']:.3f}")
            elif fmt == "frac":
                vals.append(f"{cl[key]:.0f}（{cl[key] / cl['P']:.0%}）")
            else:
                vals.append(fmt.format(cl[key]))
        o(f"| {lab} | {un} | " + " | ".join(vals) + " |")
    J["table"] = [dict(label=n, episode=str(ds["episode_name"][i]), **{k: float(v) for k, v in cl.items()})
                  for (n, i), cl in zip(picks, cells)]
    dmed = float(np.median(g["d"]))
    o(f"\n- 深さ d（学習 240 本 × 区切り 1〜12）：中央値 {dmed:.4f} m、5〜95% {pct(g['d'], (5, 95))} m（目標 0.12 m）。")
    o(f"- 幅 w：{np.unique(np.round(g['w'], 4))} m。")

    # ---- 手順5：向き
    rec_dir = fz / fx
    a_med = float(np.median(g["alpha"]))
    o("\n## 手順5：向き\n")
    o(f"- 参照実装（つり合いを直接解く）の −F_z/−F_x の中央値 {np.nanmedian(rf['mFz'] / rf['mFx']):+.4f}、"
      f"cot(α+δ)（α の中央値 {a_med:.2f}°）= {1 / math.tan(math.radians(a_med + DELTA)):+.4f}。記録の中央値 {np.median(rec_dir):+.3f}。")
    J["dir"] = dict(ref=float(np.nanmedian(rf["mFz"] / rf["mFx"])), rec=float(np.median(rec_dir)), alpha_med=a_med)
    fig_geometry(os.path.join(out, "fig_t68_geometry.png"), alpha=a_med, beta=float(np.median(rf["beta_deg"])),
                 rec_dir=float(np.median(rec_dir)))

    # ---- 手順6：Q の定義
    o("\n## 手順6：Q の定義\n")
    Lw0 = rf["L"]
    o(f"- くさびの上面の長さ L_w = d·(cot α + cot β*)（今の Q で求めた β*）：中央値 {np.median(Lw0):.3f} m、5〜95% {pct(Lw0, (5, 95))} m。"
      f"範囲は刃先の後ろ d·cot α（中央値 {np.median(g['d'] / np.tan(np.radians(g['alpha']))):.3f} m）〜前 d·cot β*（中央値 {np.median(g['d'] / np.tan(np.radians(rf['beta_deg']))):.3f} m）。")
    names = ds["episode_name"]
    cache = os.path.join(out, "heightgrid_profiles.npz")
    if os.path.exists(cache):
        z = np.load(cache)
        prof, nsnap, back = z["prof"], z["nsnap"], z["back"]
    else:
        prof, nsnap, back = grid_profiles(names)
        np.savez_compressed(cache, prof=prof, nsnap=nsnap, back=back, xi=XI, names=names)
    prof, nsnap, back = prof[:, 1:13], nsnap[:, 1:13], back[:, 1:13]
    o(f"- 高さのグリッド：区切りごとの記録の数 中央値 {np.median(nsnap):.0f}（最小 {nsnap.min()}）。記録のない区切り {(nsnap == 0).sum()}。")
    # グリッドで pile_volume_vis を作り直す（作り方の確かめ）
    Vg = window_vol(prof, -back, PILE_FRONT)
    rv = Vg / g["V"]
    o(f"- 確かめ：グリッドの断面を `pile_volume_vis` と同じ範囲（刃先の後ろ `pile_back_offset`（中央値 {np.nanmedian(back):.3f} m）〜前 2 m）で積分した体積 ÷ `pile_volume_vis`："
      f"中央値 {np.nanmedian(rv):.3f}、5〜95% {pct(rv, (5, 95))}、相関 {np.corrcoef(Vg[np.isfinite(Vg)], g['V'][np.isfinite(Vg)])[0, 1]:.3f}。")
    J["grid_check"] = dict(ratio_med=float(np.nanmedian(rv)), ratio_p5=float(np.nanpercentile(rv, 5)),
                           ratio_p95=float(np.nanpercentile(rv, 95)), back_med=float(np.nanmedian(back)))
    # 断面の分布
    pm = np.nanmedian(prof.reshape(-1, len(XI)), 0)
    tot = np.nansum(np.where((XI >= -np.nanmedian(back)) & (XI < PILE_FRONT), pm, 0))
    for lo, hi in ((-np.nanmedian(back), -0.04), (-0.04, 0.41), (0.41, 1.0), (1.0, 2.0)):
        sh = np.nansum(np.where((XI >= lo) & (XI < hi), pm, 0)) / tot
        o(f"  - 断面の中央値のうち ξ ∈ [{lo:+.2f}, {hi:+.2f}) m の割合：{sh:.0%}")
    # 変種
    acot = g["d"] / np.tan(np.radians(g["alpha"]))
    variants, summ, qsh = {}, [], {}
    variants["今の Q（固定）"] = rf["mFx"] / 1e3
    qsh["今の Q（固定）"] = rf["P_Q"] / rf["P"]
    r0 = ref_grid(g, c, phi)
    variants["Q = 0"] = r0["mFx"] / 1e3
    qsh["Q = 0"] = np.zeros_like(r0["P"])
    # Q_w（グリッド、固定値）：β* と L_w を3回くり返して合わせる
    beta = rf["beta_deg"].copy()
    for it in range(3):
        Qw = RHO / SWELL * G * window_vol(prof, -acot, g["d"] / np.tan(np.radians(beta)))
        rw = ref_grid(g, c, phi, Q=Qw)
        db = np.nanmax(np.abs(rw["beta_deg"] - beta))
        beta = rw["beta_deg"]
    o(f"- Q_w（グリッド）：β* を3回くり返して合わせた（最後の β* の変化 最大 {db:.3f}°）。Q_w ÷ 今の Q：中央値 {np.nanmedian(Qw / Q):.3f}、"
      f"5〜95% {pct(Qw / Q, (5, 95))}。L_w の中央値 {np.nanmedian(rw['L']):.3f} m。")
    variants["Q_w グリッド（固定）"] = rw["mFx"] / 1e3
    qsh["Q_w グリッド（固定）"] = rw["P_Q"] / rw["P"]
    qg = Qw / (g["w"] * rw["L"])
    rq = ref_grid(g, c, phi, q=qg)
    variants["q グリッド（β で変わる）"] = rq["mFx"] / 1e3
    qsh["q グリッド（β で変わる）"] = rq["P_Q"] / rq["P"]
    o(f"- q（グリッド）= Q_w / (w·L_w)：中央値 {np.nanmedian(qg):.0f} Pa。β* の中央値 {np.nanmedian(rq['beta_deg']):.2f}°（固定の Q_w では {np.nanmedian(rw['beta_deg']):.2f}°）。")
    # 比例の近似【推】
    beta = rf["beta_deg"].copy()
    for it in range(3):
        Qp = Q * (acot + g["d"] / np.tan(np.radians(beta))) / PILE_FRONT
        rp = ref_grid(g, c, phi, Q=Qp)
        beta = rp["beta_deg"]
    variants["Q×L_w/2m（固定）【推】"] = rp["mFx"] / 1e3
    qsh["Q×L_w/2m（固定）【推】"] = rp["P_Q"] / rp["P"]
    rpq = ref_grid(g, c, phi, q=Q / (g["w"] * PILE_FRONT))
    variants["q = Q/(w·2m)【推】"] = rpq["mFx"] / 1e3
    qsh["q = Q/(w·2m)【推】"] = rpq["P_Q"] / rpq["P"]
    o(f"- 比例の近似【推】：Q × L_w / 2 m（くり返して合わせた Q_w ÷ Q の中央値 {np.nanmedian(Qp / Q):.3f}）、上載圧の形では q = Q/(w·2 m)（L_w によらない）。\n")
    o("| Q の取り方 | 比の中央値 | 5〜95% | 1 本ごとの比と c の相関 | φ の相関 | log(比) の c 係数 | φ 係数 | log(比) の決定係数 | 共通の補正 a·F+b の決定係数 | Q の項の割合 | 解けない区切り |")
    o("|---|---|---|---|---|---|---|---|---|---|---|")
    for n, pred in variants.items():
        s = ratio_summary(n, fx, pred, c, phi, qsh[n])
        summ.append(s)
        o(f"| {n} | {s['med']:.3f} | {s['p5']:.3f}〜{s['p95']:.3f} | {s['corr_c']:+.2f} | {s['corr_phi']:+.2f} | {s['lr_coef'][1]:+.3f} | "
          f"{s['lr_coef'][2]:+.3f} | {s['lr_r2']:.2f} | {s['common_r2']:.2f} | {s['qshare']:.2f} | {s['unsolved']} |")
    J["variants"] = summ
    # 区切りごとの比
    o("\n区切りごとの比の中央値：\n")
    o("| Q の取り方 | " + " | ".join(str(k + 1) for k in range(12)) + " |")
    o("|---|" + "---|" * 12)
    for n, pred in variants.items():
        o(f"| {n} | " + " | ".join(f"{np.nanmedian(fx[:, k] / pred[:, k]):.2f}" for k in range(12)) + " |")
    fig_ratio(os.path.join(out, "fig_t68_ratio_Q.png"), variants, fx, c, phi)

    md = "\n".join(L) + "\n"
    open(os.path.join(out, "check_fee_t68.md"), "w").write(md)
    json.dump(J, open(os.path.join(out, "check_fee_t68.json"), "w"), ensure_ascii=False, indent=1, default=float)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
