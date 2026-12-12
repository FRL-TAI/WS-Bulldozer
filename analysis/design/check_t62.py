"""
T62：確定した推定の作業（深さ 12 cm・L = 8.125 m）で、既知とした ρ と地山の元の締固めの程度がずれたときの
(c, φ) の推定の偏り（感度）を出す。

置き場所: analysis/design/check_t62.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/design/check_t62.py [--boot 1000] [--report data/design/t62/report_t62.md]

notes：decisions/2026-12-13_推定の作業を12cm・8.125mに確定する.md、handoff/NEXT.md の T62

記録：基準・φ ±10°・c ±1.5 kPa は T61（data/design/t61/run_*、ex_design_d12_*）、
      ρ ±100 kg/m³・締固め ±0.03 は T62（data/design/t62/run_*、ex_design_d12_rho_*・k_*）。
行の選び方・区切り・力と地形の Σ・J・F（水増しを引いたもの）は check_t61.py と同じ（関数をそのまま使う）。

偏り：x（ρ または K）の真の値が既知とした値より Δx だけずれていると、観測の平均が J_x Δx だけずれ、
  (φ, c) の推定は δθ = F⁻¹ Σ_作業 Jᵀ Σ⁻¹ J_x Δx だけ偏る（F は力と地形の和、水増しを引いたもの）。
  J（φ・c）は範囲比あたり、J_x は物理量あたり（ρ は kg/m³、K は程度）の中心差分。δθ は範囲比（φ 25°、c 30 kPa）。
  J_x の点と J の点は別のエピソードなので、Jᵀ Σ⁻¹ J_x に雑音による偏りはない。
信号 ÷ 標準偏差（J_ρ・J_K）：§5 の3条件を、(φ, c) と同じ作り方で x の1列について出す
  （信号 J_xᵀΣ⁻¹J_x − 水増し、標準偏差は点ごとにエピソードを選び直すブートストラップ）。
ブートストラップ：力と地形で同じエピソードを選び直す。F の標本は check_t61 と同じく偏り（平均 − 点推定）を引き、
  分子の標本も同じように偏りを引く。δθ の幅は F が正定値の標本の 16〜84%。
"""
import argparse
import math
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_t60 as t60                      # noqa: E402
import check_t61 as t61                      # noqa: E402
from check_ident import DESIGN               # noqa: E402
from check_physics import BIN                # noqa: E402

WS = t60.WS
NAMES = t61.NAMES                            # ["φ", "c"]
RANGE = {"φ": 25.0, "c": 30.0}               # 範囲比 → 物理量（°・kPa）
SENS = {
    # x：(点の重み（物理量あたりの中心差分）, 物理量の単位, 範囲, Δx の候補)
    "ρ": ({"rho_p100": 1 / 200.0, "rho_m100": -1 / 200.0}, "kg/m³", 1474.0, (35.0, 100.0)),
    "K": ({"k_p0p03": 1 / 0.06, "k_m0p03": -1 / 0.06}, "", 1.0, (0.01, 0.03)),
}
SENS_POINTS = [k for v in SENS.values() for k in v[0]]
DKEY = "d12"
L_MAIN = 8.125
LS = (7.5, 8.125, 9.375)
GROUPS = {"meas+terr": "実機で測れる力＋地形（主）", "meas": "実機で測れる力だけ（参考）"}

# check_t61 の読み込みを T62 の記録・点まで広げる
t61.PATTERNS = t61.PATTERNS + ["data/design/t62/run_*"]
t61.POINTS = list(t60.POINTS) + SENS_POINTS


# ---------------------------------------------------------------- 作業
def tasks(eps, bins, L, group):
    bL = [b for b in bins if (b + 1) * BIN <= L + 1e-9]
    Tm = t61.force_task(eps, bL, "meas", 1.0)
    if group == "meas":
        return [Tm]
    return [Tm, t61.terrain_task(eps, bL[-1])]


def jx(T, x, mean=None):
    mean = mean or {k: v.mean(axis=0) for k, v in T["X"].items()}
    return sum(wt * mean[k] for k, wt in SENS[x][0].items())


def num_point(Ts, x):
    """Σ_作業 Jᵀ Σ⁻¹ J_x（(φ, c) の2成分）"""
    out = np.zeros(2)
    for T in Ts:
        Jm = np.column_stack([T["J"][n] for n in NAMES])
        out += Jm.T @ T["Sinv"] @ jx(T, x)
    return out


def sens_signal(Ts, x):
    """J_x の §5 の3条件（信号 = J_xᵀΣ⁻¹J_x − 水増し、χ²、水増し ÷ F）。ブートストラップの sd は別に出す"""
    F, infl, chi, dof = 0.0, 0.0, 0.0, 0
    for T in Ts:
        Jx = jx(T, x)
        f = float(Jx @ T["Sinv"] @ Jx)
        trk = {}
        for k, wt in SENS[x][0].items():
            Xk = T["X"][k]
            r = Xk - Xk.mean(axis=0)
            trk[k] = float(np.einsum("ij,jk,ik->i", r, T["Sinv"], r).mean()) * len(Xk) / (len(Xk) - 1)
        i_ = sum(wt ** 2 * trk[k] / len(T["X"][k]) for k, wt in SENS[x][0].items())
        F += f
        infl += i_
        chi += f / (i_ / T["d"])
        dof += T["d"]
    return dict(F=F, infl=infl, sig=F - infl, p=float(stats.chi2.sf(chi, dof)), ratio=infl / F)


def boot(Ts, B, seed=1):
    """F（水増しを引いた和）・分子（ρ・K）・J_x の信号の標本"""
    rng = np.random.default_rng(seed)
    need = sorted({k for n in NAMES for k in DESIGN[n][1]} | {k for v in SENS.values() for k in v[0]})
    nrep = Ts[0]["nrep"]
    out = dict(F=[], num={x: [] for x in SENS}, sig={x: [] for x in SENS})
    for _ in range(B):
        idx = {k: rng.integers(0, nrep[k], nrep[k]) for k in need}
        Ftot = np.zeros((2, 2))
        num = {x: np.zeros(2) for x in SENS}
        sig = {x: 0.0 for x in SENS}
        for T in Ts:
            mb, tr = {}, {}
            for k in need:
                Xk = T["X"][k][idx[k]]
                mb[k] = Xk.mean(axis=0)
                r = Xk - mb[k]
                tr[k] = float(np.einsum("ij,jk,ik->i", r, T["Sinv"], r).mean()) * len(Xk) / (len(Xk) - 1)
            Jm = np.column_stack([T["mask"][i] * sum(wt * mb[k] for k, wt in DESIGN[n][1].items()) for i, n in enumerate(NAMES)])
            infl = np.array([T["mask"][i] * sum(wt ** 2 * tr[k] / nrep[k] for k, wt in DESIGN[n][1].items()) for i, n in enumerate(NAMES)])
            Ftot += Jm.T @ T["Sinv"] @ Jm - np.diag(infl)
            for x in SENS:
                Jx = sum(wt * mb[k] for k, wt in SENS[x][0].items())
                num[x] += Jm.T @ T["Sinv"] @ Jx
                sig[x] += float(Jx @ T["Sinv"] @ Jx) - sum(wt ** 2 * tr[k] / nrep[k] for k, wt in SENS[x][0].items())
        out["F"].append(Ftot)
        for x in SENS:
            out["num"][x].append(num[x])
            out["sig"][x].append(sig[x])
    return {"F": np.array(out["F"]), "num": {x: np.array(v) for x, v in out["num"].items()},
            "sig": {x: np.array(v) for x, v in out["sig"].items()}}


def analyse(Ts, B):
    r = t61.analyse(Ts, B)                     # 判定・下限・F（水増しを引いたもの）は check_t61 と同じ
    Fs = r["Fs"]
    S = boot(Ts, B)
    Fb = S["F"] - (S["F"].mean(axis=0) - Fs)
    pdm = np.array([np.linalg.eigvalsh(x).min() > 0 for x in Fb])
    jb = np.array([np.sqrt(np.diag(np.linalg.inv(x))) for x in Fb[pdm]])
    r["sens"] = {}
    for x in SENS:
        n0 = num_point(Ts, x)
        nb = S["num"][x] - (S["num"][x].mean(axis=0) - n0)
        d0 = np.linalg.solve(Fs, n0) if r["pd0"] else np.full(2, math.nan)   # 範囲比 / x の物理量
        db = np.array([np.linalg.solve(f, n) for f, n in zip(Fb[pdm], nb[pdm])])
        sg = sens_signal(Ts, x)
        sb = S["sig"][x] - (S["sig"][x].mean() - sg["sig"])
        sd = float(np.std(sb, ddof=1))
        sg.update(sd=sd, ss=sg["sig"] / sd if sd > 0 else math.nan)
        sg["ok"] = bool(sg["p"] < 0.05 and sg["ratio"] < 0.5 and sg["ss"] >= 2)
        # 下限との比（標本ごとに、同じ標本の下限で割る）
        rb = np.abs(db) / jb
        r["sens"][x] = dict(d0=d0, dq=np.percentile(db, [16, 50, 84], axis=0), ratio_q=np.percentile(rb, [16, 50, 84], axis=0), sig=sg,
                            n0=n0)
    r["jb"] = jb
    return r


def whiten_cos(T, a, b):
    W = np.linalg.cholesky(T["Sinv"]).T
    u, v = W @ a, W @ b
    return float(u @ v / np.linalg.norm(u) / np.linalg.norm(v))


# ---------------------------------------------------------------- 記録の確かめ
def record_table(p):
    p("## 1. 記録：Unity に渡った値と、作業の実行（走行距離 8.125 m まで）\n")
    p("ρ・maxDensity はラベルの列（label_rho0・label_maxDensity）、削っている層の締固めの程度は state_cut_compaction_mean の、"
      "選んだ行（±1 cm に入った後、走行距離 ≤ 8.125 m）の平均。「その場の密度」は ρ × 削っている層の締固めの程度。"
      "刃の前の山の密度は pile_bulk_density の同じ行の中央値。失速の行・深さのずれの 95% 点は check_t61.py と同じ定義で、走行距離 ≤ 8.125 m に限った。\n")
    p("| 点 | 本数（ok） | ρ [kg/m³] | maxDensity | 削っている層の締固め | その場の密度 [kg/m³] | 山の密度 [kg/m³] | 失速の行（最大） | 深さのずれの 95% 点 中央値・最大 [cm] | 4 cm 超 |")
    p("|---|---|---|---|---|---|---|---|---|---|")
    rows_all = {}
    for pt, path, r in t61.records(f"ex_design_{DKEY}_"):
        if pt not in ["base"] + SENS_POINTS:
            continue
        rows_all.setdefault(pt, [])
        if str(r.get("status")) != "ok" or path is None:
            rows_all[pt].append(None)
            continue
        df = pd.read_csv(path)
        rows, _, _ = t60.select_rows(df, t60.DEPTHS[DKEY])
        rr = rows[rows["distance"] <= L_MAIN + 1e-9]
        run = df[(df["phase"] == "running") & (df["distance"] <= L_MAIN)]
        fw = run[run["cmd_vx"] > 0.05]
        rows_all[pt].append(dict(
            rho=float(df["label_rho0"].iloc[0]), maxd=float(df["label_maxDensity"].iloc[0]),
            k=float(rr["state_cut_compaction_mean"].mean()),
            pile=float(rr["pile_bulk_density"].median()) if "pile_bulk_density" in rr else math.nan,
            stall=float((fw["v_forward"] < 0.2 * fw["cmd_vx"]).mean()),
            dev=float(np.percentile(np.abs(rr["depth"] - rr["target_depth"]), 95))))
    for pt in ["base"] + SENS_POINTS:
        v = [x for x in rows_all.get(pt, []) if x]
        if not v:
            p(f"| {pt} | 0 | | | | | | | | |")
            continue
        a = lambda key: np.array([x[key] for x in v])
        p(f"| {pt} | {len(v)}/{len(rows_all[pt])} | {np.mean(a('rho')):.0f} | {np.mean(a('maxd')):.1f} | {np.mean(a('k')):.4f} | "
          f"{np.mean(a('rho') * a('k')):.0f} | {np.nanmean(a('pile')):.0f} | {a('stall').max():.1%} | "
          f"{np.median(a('dev')) * 100:.2f}・{a('dev').max() * 100:.2f} | {int((a('dev') > 0.04).sum())} |")
    p("")


# ---------------------------------------------------------------- 本体
def main():
    ap = argparse.ArgumentParser(description="T62：ρ・地山の締固めのずれによる (c, φ) の偏り")
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--report")
    a = ap.parse_args()
    out = []
    p = out.append
    p("# T62 既知とした ρ・地山の締固めの程度のずれによる (c, φ) の偏り（12 cm）\n")
    p("偏り δθ = F⁻¹ Σ Jᵀ Σ⁻¹ J_x Δx（F は力と地形の和、水増しを引いたもの）。Δx は「真の値 − 既知とした値」。"
      "J_ρ は ρ ±100 kg/m³、J_K は締固めの程度 ±0.03 の中心差分（各 6 本）。"
      "観測・Σ・J（φ・c）は check_t61.py と同じ（地形は L で終わる区切りの平均）。下限・幅は check_t61 と同じ作り方。"
      "幅は F が正定値のブートストラップの標本の 16〜84%（中央値も並べる）。\n")
    record_table(p)

    eps, info = t61.load_depth(DKEY)
    missing = [k for k in t61.POINTS if k not in eps]
    if missing:
        p(f"点がそろっていない：{missing}（{ {k: len(v) for k, v in eps.items()} }）")
        print("\n".join(out))
        return
    bins = t61.common_bins(eps)
    p(f"点ごとの本数：" + "、".join(f"{k} {len(eps[k])}" for k in t61.POINTS) + f"。使う区切り {bins[0]}〜{bins[-1]}。\n")

    res = {}
    for g in GROUPS:
        for L in LS:
            res[(g, L)] = analyse(tasks(eps, bins, L, g), a.boot)

    # ---- 2. J_x の信号
    p("## 2. J_ρ・J_K の信号（§5 の3条件）\n")
    p("| 組 | L [m] | x | χ² の p | 水増し ÷ F | 信号 ÷ 標準偏差 | 判定 |")
    p("|---|---|---|---|---|---|---|")
    for g in GROUPS:
        for L in LS:
            for x in SENS:
                s = res[(g, L)]["sens"][x]["sig"]
                p(f"| {GROUPS[g]} | {L:g} | {x} | {s['p']:.2g} | {s['ratio']:.2f} | {s['ss']:.2f} | {'○' if s['ok'] else '×'} |")
    p("")

    # ---- 3. 偏りの表
    p("## 3. 偏り\n")
    p("各セルは点推定（16〜84%）。「下限との比」は |δθ| ÷ (c, φ) の2つ同時の下限（標本ごとに同じ標本の下限で割った比の 16〜84%）。\n")
    for g in GROUPS:
        for L in LS:
            r = res[(g, L)]
            p(f"### {GROUPS[g]}、L = {L:g} m（下限：φ {r['joint0'][0]:.3f}・c {r['joint0'][1]:.3f}、c・φ の判定 "
              f"{'○' if r['par']['c']['ok'] else '×'}・{'○' if r['par']['φ']['ok'] else '×'}）\n")
            p("| x | Δx | δφ（範囲比） | δφ [°] | δφ ÷ 下限 | δc（範囲比） | δc [kPa] | δc ÷ 下限 |")
            p("|---|---|---|---|---|---|---|---|")
            for x, (w, unit, x0, dxs) in SENS.items():
                s = r["sens"][x]
                for dx in dxs:
                    cells = []
                    for i, n in enumerate(NAMES):
                        d0, q = s["d0"][i] * dx, s["dq"][:, i] * dx
                        rq = s["ratio_q"][:, i] * dx
                        cells += [f"{d0:+.3f}（{q[0]:+.3f}〜{q[2]:+.3f}）",
                                  f"{d0 * RANGE[n]:+.2f}（{q[0] * RANGE[n]:+.2f}〜{q[2] * RANGE[n]:+.2f}）",
                                  f"{abs(d0) / r['joint0'][i]:.2f}（{rq[0]:.2f}〜{rq[2]:.2f}）"]
                    p(f"| {x} | {'+' if dx > 0 else ''}{dx:g} {unit} | " + " | ".join(cells) + " |")
            p("")

    # ---- 4. 求める精度
    p("## 4. 偏りが下限と同じになる Δx（ρ・締固めに求める精度）\n")
    p("Δx* = 下限 ÷ |δθ/Δx|（点推定。括弧は標本ごとの Δx* の 16〜84%）。この Δx* より小さいずれなら、偏りは下限より小さい。\n")
    p("| 組 | L [m] | x | φ について | c について | 2つのうち厳しい方 |")
    p("|---|---|---|---|---|---|")
    need = {}
    for g in GROUPS:
        for L in LS:
            r = res[(g, L)]
            for x, (w, unit, x0, dxs) in SENS.items():
                s = r["sens"][x]
                cells, vals = [], []
                for i, n in enumerate(NAMES):
                    v = r["joint0"][i] / abs(s["d0"][i])
                    q = 1.0 / s["ratio_q"][::-1, i]
                    vals.append(v)
                    rel = f"、{v / x0:.1%}" if x == "ρ" else ""
                    cells.append(f"{v:.3g} {unit}{rel}（{q[0]:.3g}〜{q[2]:.3g}）")
                need[(g, L, x)] = vals
                p(f"| {GROUPS[g]} | {L:g} | {x} | " + " | ".join(cells) + f" | {min(vals):.3g} {unit} |")
    p("")

    # ---- 5. 向き
    p("## 5. 偏りの向き：ρ と締固めのずれは同じ向きに効くか\n")
    p("その場の密度 ρ·K を同じだけ（+1%）変えたときの偏りを並べる（ρ +14.74 kg/m³ と K +0.01）。"
      "「白色化した cos」は Σ^{-1/2} を掛けた J_ρ と J_K の cos（作業ごと）。AGX の密度が ρ·K だけで決まるなら、2行は一致し cos は +1 に近い。\n")
    p("| 組 | L [m] | x（+1% の密度） | δφ（範囲比） | δc（範囲比） | J_ρ と J_K の白色化した cos（力・地形） | J_x の大きさの比 |J_ρ·ρ0| ÷ |J_K| |")
    p("|---|---|---|---|---|---|---|")
    for g in GROUPS:
        for L in LS:
            r = res[(g, L)]
            Ts = tasks(eps, bins, L, g)
            coss = [whiten_cos(T, jx(T, "ρ"), jx(T, "K")) for T in Ts]
            Wn = lambda T, v: float(np.linalg.norm(np.linalg.cholesky(T["Sinv"]).T @ v))
            ratios = [Wn(T, jx(T, "ρ") * 1474.0) / Wn(T, jx(T, "K")) for T in Ts]
            for x, step in (("ρ", 14.74), ("K", 0.01)):
                d = r["sens"][x]["d0"] * step
                q = r["sens"][x]["dq"] * step
                p(f"| {GROUPS[g]} | {L:g} | {x} | {d[0]:+.3f}（{q[0, 0]:+.3f}〜{q[2, 0]:+.3f}） | {d[1]:+.3f}（{q[0, 1]:+.3f}〜{q[2, 1]:+.3f}） | "
                  + ("・".join(f"{c:+.2f}" for c in coss) if x == "ρ" else "") + " | "
                  + ("・".join(f"{v:.2f}" for v in ratios) if x == "ρ" else "") + " |")
    p("")
    p("J_ρ・J_K と J_φ・J_c の白色化した cos（L = 8.125 m、作業ごと：力・地形）：\n")
    Ts = tasks(eps, bins, L_MAIN, "meas+terr")
    for x in SENS:
        p(f"- {x}：" + "；".join(
            f"{lab} " + "、".join(f"{n} {whiten_cos(T, jx(T, x), T['J'][n]):+.2f}" for n in NAMES)
            for lab, T in zip(("力", "地形"), Ts)))
    p("")

    # ---- 6. 地形を入れた効き
    p("## 6. 地形を入れたことによる感度の変化（L = 8.125 m、Δρ 35 kg/m³・ΔK 0.01）\n")
    p("| x | Δx | δφ：力だけ → 力＋地形（範囲比） | δφ ÷ 下限：力だけ → 力＋地形 | δc：力だけ → 力＋地形（範囲比） | δc ÷ 下限：力だけ → 力＋地形 |")
    p("|---|---|---|---|---|---|")
    for x, dx in (("ρ", 35.0), ("K", 0.01)):
        r0, r1 = res[("meas", L_MAIN)], res[("meas+terr", L_MAIN)]
        cells = []
        for i in range(2):
            a0, a1 = r0["sens"][x]["d0"][i] * dx, r1["sens"][x]["d0"][i] * dx
            cells += [f"{a0:+.3f} → {a1:+.3f}", f"{abs(a0) / r0['joint0'][i]:.2f} → {abs(a1) / r1['joint0'][i]:.2f}"]
        p(f"| {x} | {dx:g} | " + " | ".join(cells) + " |")
    p("")

    # ---- 7. 締固めの折れ目：片側の差分
    p("## 7. 締固めの片側の差分（折れ目の確かめ、L = 8.125 m、ΔK 0.01）\n")
    p("phase1 では締固めの程度 1.0 が折れ目で、両側で効き方が違った（docs/phase1.md §8.8）。"
      "中心差分の J_K は折れ目をまたいだ割線なので、締まった側（k_p0p03 − base）・緩い側（base − k_m0p03）の片側の差分でも出す。"
      "片側の J_K は基準の 15 本を使うが、φ・c の J の点とは別のエピソードなので分子に雑音の偏りはない。\n")
    p("| 組 | J_K | J_K の信号 ÷ 標準偏差 | δφ（範囲比） | δφ ÷ 下限 | δc（範囲比） | δc ÷ 下限 | ΔK*（φ・c） |")
    p("|---|---|---|---|---|---|---|---|")
    keep = SENS["K"]
    for g in GROUPS:
        for lab, w in (("中心差分", keep[0]), ("締まった側", {"k_p0p03": 1 / 0.03, "base": -1 / 0.03}),
                       ("緩い側", {"base": 1 / 0.03, "k_m0p03": -1 / 0.03})):
            SENS["K"] = (w,) + keep[1:]
            r = analyse(tasks(eps, bins, L_MAIN, g), a.boot)
            sk = r["sens"]["K"]
            d, q = sk["d0"] * 0.01, sk["dq"] * 0.01
            need_ = [r["joint0"][i] / abs(sk["d0"][i]) for i in range(2)]
            p(f"| {GROUPS[g]} | {lab} | {sk['sig']['ss']:.2f} | {d[0]:+.3f}（{q[0, 0]:+.3f}〜{q[2, 0]:+.3f}） | {abs(d[0]) / r['joint0'][0]:.2f} | "
              f"{d[1]:+.3f}（{q[0, 1]:+.3f}〜{q[2, 1]:+.3f}） | {abs(d[1]) / r['joint0'][1]:.2f} | {need_[0]:.4f}・{need_[1]:.4f} |")
    SENS["K"] = keep
    p("")
    p("地形の3成分の点ごとの平均（L = 8.125 m の区切り）：\n")
    bL = [b for b in bins if (b + 1) * BIN <= L_MAIN + 1e-9]
    Tt = t61.terrain_task(eps, bL[-1])
    for k in ("k_m0p03", "base", "k_p0p03", "rho_m100", "rho_p100", "phi_m10", "phi_p10"):
        m = Tt["X"][k].mean(axis=0)
        se = Tt["X"][k].std(axis=0, ddof=1) / math.sqrt(len(Tt["X"][k]))
        p(f"- {k}：" + "、".join(f"{c} {v:.3f}±{e:.3f}" for c, v, e in zip(t61.TOBS, m, se)) + " m³")
    p("")

    text = "\n".join(out)
    print(text)
    if a.report:
        os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
