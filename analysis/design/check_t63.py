"""
T63：確定した推定の作業（深さ 12 cm・L = 8.125 m）で、
  (1) 地形の観測から vis_net_neg を外した場合（組B）と今の観測（組A）の (c, φ) の下限・L*・締固めへの感度を比べ、
  (2) s のずれによる (c, φ) の偏りと、12 本に増やした ρ の偏りを、組A・組B のそれぞれで出す。

置き場所: analysis/design/check_t63.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/design/check_t63.py [--boot 1000] [--report data/design/t63/report_t63.md]

notes：decisions/2026-12-13_地山の締固めは推定せず既知とする.md、decisions/2026-12-13_T62の未解決の扱い.md、
       handoff/NEXT.md の T63

記録：基準・φ ±10°・c ±1.5 kPa は T61（data/design/t61/run_*、ex_design_d12_*）、
      ρ ±100 kg/m³（T62 の 6 本＋T63 の 6 本）・締固め ±0.03 は T62、s ±0.06 は T63（data/design/t63/run_*）。
行の選び方・区切り・力の Σ・J・F（水増しを引いたもの）・ブートストラップは check_t61.py・check_t62.py と同じ
（関数をそのまま使う）。地形の Σ は check_t61.terrain_task と同じ作り方で、組B では使う成分だけの標本共分散＋
雑音の下限、Σ⁻¹ に (n − d − 2)/(n − 1)。

組：
  A  meas+terrA：実機で測れる力＋地形3成分（vis_net_pos・vis_net_neg・pile_volume_vis_wide）＝ T61・T62 の主の組
  B  meas+terrB：実機で測れる力＋地形2成分（vis_net_pos・pile_volume_vis_wide）
  参考 meas：実機で測れる力だけ

締固めの「削っている層の値」：設定した初期値の差分を、削っている層の締固めの程度（state_cut_compaction_mean、
選んだ行で走行距離 ≤ 8.125 m の平均）の差分に換算する。中心差分では (k_p − k_m)/0.06、片側では (k_p − base)/0.03・
(base − k_m)/0.03 の比を掛ける（層の値で見た ΔK* = 設定値の ΔK* × 比）。
"""
import argparse
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_t60 as t60                      # noqa: E402
import check_t61 as t61                      # noqa: E402
import check_t62 as t62                      # noqa: E402  （import で t61.PATTERNS に t62 が足される）
from check_physics import BIN                # noqa: E402

NAMES = t61.NAMES                            # ["φ", "c"]
RANGE = t62.RANGE
DKEY = "d12"
L_MAIN = 8.125
LS_MAIN = [round(x * BIN, 4) for x in range(4, 16)]     # 2.5〜9.375 m
GROUPS = {
    "A": ("実機で測れる力＋地形3成分（組A）", [0, 1, 2]),
    "B": ("実機で測れる力＋地形2成分（組B、vis_net_neg なし）", [0, 2]),
    "meas": ("実機で測れる力だけ（参考）", None),
}
S_POINTS = {"s_p0p06": 1 / 0.12, "s_m0p06": -1 / 0.12}
K_SETTINGS = {"k_m0p03": 0.97, "base": 1.0, "k_p0p03": 1.03}

t61.PATTERNS = t61.PATTERNS + ["data/design/t63/run_*"]


# ---------------------------------------------------------------- 作業
def terrain_task_cols(eps, b, cols):
    X = {k: np.array([[e[t61.TOBS[c]].get(b, math.nan) for c in cols] for e in v]) for k, v in eps.items()}
    n = len(X["base"])
    d = len(cols)
    S = np.cov(X["base"], rowvar=False).reshape(d, d) + np.diag(t61.TFLOOR[cols] ** 2)
    return t61.task_from(X, S, (n - d - 2) / (n - 1))


def tasks(eps, bins, L, g):
    bL = [b for b in bins if (b + 1) * BIN <= L + 1e-9]
    Tm = t61.force_task(eps, bL, "meas", 1.0)
    cols = GROUPS[g][1]
    return [Tm] if cols is None else [Tm, terrain_task_cols(eps, bL[-1], cols)]


def layer_k(eps_records):
    """点ごと：削っている層の締固めの程度（選んだ行、走行距離 ≤ 8.125 m の平均）のエピソードごとの値"""
    out = {}
    for pt, path, r in t61.records(f"ex_design_{DKEY}_"):
        if pt not in K_SETTINGS or path is None or str(r.get("status")) != "ok":
            continue
        df = pd.read_csv(path)
        rows, _, _ = t60.select_rows(df, t60.DEPTHS[DKEY])
        rr = rows[rows["distance"] <= L_MAIN + 1e-9]
        out.setdefault(pt, []).append(float(rr["state_cut_compaction_mean"].mean()))
    return {k: np.array(v) for k, v in out.items()}


def episode_table(p, pts):
    """収集した点の記録（ρ・s のラベル・失速・深さのずれ）"""
    p("| 点 | 本数（ok） | ρ [kg/m³] | s | 削っている層の締固め | 山の密度 [kg/m³] | 失速の行（最大） | 深さのずれの 95% 点 中央値・最大 [cm] | 4 cm 超 |")
    p("|---|---|---|---|---|---|---|---|---|")
    rows_all = {}
    for pt, path, r in t61.records(f"ex_design_{DKEY}_"):
        if pt not in pts:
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
            rho=float(df["label_rho0"].iloc[0]),
            s=float(df["label_swell"].iloc[0]) if "label_swell" in df else math.nan,
            k=float(rr["state_cut_compaction_mean"].mean()),
            pile=float(rr["pile_bulk_density"].median()) if "pile_bulk_density" in rr else math.nan,
            stall=float((fw["v_forward"] < 0.2 * fw["cmd_vx"]).mean()),
            dev=float(np.percentile(np.abs(rr["depth"] - rr["target_depth"]), 95))))
    for pt in pts:
        v = [x for x in rows_all.get(pt, []) if x]
        if not v:
            p(f"| {pt} | 0 | | | | | | | |")
            continue
        a = lambda key: np.array([x[key] for x in v])
        p(f"| {pt} | {len(v)}/{len(rows_all[pt])} | {np.mean(a('rho')):.0f} | {np.nanmean(a('s')):.3f} | {np.mean(a('k')):.4f} | "
          f"{np.nanmean(a('pile')):.0f} | {a('stall').max():.1%} | {np.median(a('dev')) * 100:.2f}・{a('dev').max() * 100:.2f} | "
          f"{int((a('dev') > 0.04).sum())} |")
    p("")


def fmt_need(v, unit, x0=None):
    rel = f"、{v / x0:.1%}" if x0 else ""
    return f"{v:.3g}{(' ' + unit) if unit else ''}{rel}"


# ---------------------------------------------------------------- 本体
def main():
    ap = argparse.ArgumentParser(description="T63：vis_net_neg を外した観測の評価と、s・ρ のずれによる (c, φ) の偏り")
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--part", choices=["1", "all"], default="all", help="1：組A・組B の比較だけ（T63 の収集の前）")
    ap.add_argument("--report")
    a = ap.parse_args()
    out = []
    p = out.append
    p("# T63 地形から vis_net_neg を外した観測（組B）と、s・ρ のずれによる (c, φ) の偏り（12 cm）\n")
    p("組A：実機で測れる力＋地形3成分（vis_net_pos・vis_net_neg・pile_volume_vis_wide）。組B：実機で測れる力＋地形2成分（vis_net_pos・pile_volume_vis_wide）。"
      "Σ・J・F（水増しを引いたもの）・判定・ブートストラップは check_t61.py・check_t62.py と同じ。下限は範囲比（φ 25°、c 30 kPa）、"
      "判定のセルは「χ² の p / 水増し ÷ F / 信号 ÷ 標準偏差 / 判定」。\n")

    # ---- 使う点
    sens = {"K": t62.SENS["K"]}
    if a.part == "all":
        sens["ρ"] = t62.SENS["ρ"]
        sens["s"] = (S_POINTS, "", 1.28, (0.02, 0.06))
    t62.SENS.clear()
    t62.SENS.update(sens)
    t61.POINTS = list(t60.POINTS) + [k for v in sens.values() for k in v[0]]
    eps, info = t61.load_depth(DKEY)
    missing = [k for k in t61.POINTS if k not in eps]
    if missing:
        p(f"点がそろっていない：{missing}（{ {k: len(v) for k, v in eps.items()} }）")
        print("\n".join(out))
        return
    bins = t61.common_bins(eps)
    p("点ごとの本数：" + "、".join(f"{k} {len(eps[k])}" for k in t61.POINTS) + f"。使う区切り {bins[0]}〜{bins[-1]}。\n")

    # ---- 1. L ごとの表（組A・組B）
    p("## 1. 距離 L ごとの (c, φ) の2つ同時（組A・組B）\n")
    resL = {}
    for g in ("A", "B"):
        p(f"### {GROUPS[g][0]}\n")
        p("| L [m] | c | φ | 下限 c | 下限 φ | c–φ の相関 | 正定値の標本 | F_φφ の力の割合 | φ ≤ 0.20（点・84%） |")
        p("|---|---|---|---|---|---|---|---|---|")
        for L in LS_MAIN:
            r = t61.analyse(tasks(eps, bins, L, g), a.boot)
            resL[(g, L)] = r
            share = r["Fs_each"][0][0, 0] / r["Fs"][0, 0] if r["Fs"][0, 0] > 0 else math.nan
            p(f"| {L:.4g} | {t61.cell(r, 'c')} | {t61.cell(r, 'φ')} | {t61.jcell(r, 1)} | {t61.jcell(r, 0)} | {r['corr']:+.2f} | {r['pdfrac']:.0%} | "
              f"{share:.0%} | {'○' if t61.reach(r, False) else '×'}・{'○' if t61.reach(r, True) else '×'} |")
        p("")
    p("**L*（c・φ ○ かつ φ の下限 ≤ 0.20 になる最短の L < 10 m）**\n")
    p("| 組 | 最初に c・φ ○ | L*（点推定） | L*（84% 点） | 以降ずっと届く（点推定） | 8.125 m の下限 φ（16〜84%） | 8.125 m の下限 c（16〜84%） |")
    p("|---|---|---|---|---|---|---|")
    for g in ("A", "B"):
        ok = [L for L in LS_MAIN if t61.both_ok(resL[(g, L)])]
        cells = []
        for use84 in (False, True):
            hit = [L for L in LS_MAIN if t61.reach(resL[(g, L)], use84)]
            r9 = resL[(g, LS_MAIN[-1])]
            cells.append(f"{hit[0]:.4g} m" if hit else f"届かない（9.375 m：{r9['joint0'][0]:.3f}・{r9['q'][2, 0]:.3f}）")
        flags = [t61.reach(resL[(g, L)], False) for L in LS_MAIN]
        after = [L for i, L in enumerate(LS_MAIN) if all(flags[i:])]
        r8 = resL[(g, L_MAIN)]
        first = f"{ok[0]:.4g} m" if ok else "なし"
        aft = f"{after[0]:.4g} m" if after else "—"
        p(f"| {GROUPS[g][0]} | {first} | {cells[0]} | {cells[1]} | {aft} | {t61.jcell(r8, 0)} | {t61.jcell(r8, 1)} |")
    p("")

    # ---- 2. 締固めの感度（L = 8.125 m）
    kl = layer_k(eps)
    km = {k: float(v.mean()) for k, v in kl.items()}
    conv = {"中心差分": (km["k_p0p03"] - km["k_m0p03"]) / 0.06,
            "締まった側": (km["k_p0p03"] - km["base"]) / 0.03,
            "緩い側": (km["base"] - km["k_m0p03"]) / 0.03}
    p("## 2. 締固めのずれの感度（L = 8.125 m、ΔK 0.01 は設定した初期値）\n")
    p("削っている層の締固めの程度（平均）：" + "、".join(f"{k} {km[k]:.4f}（{len(kl[k])} 本）" for k in ("k_m0p03", "base", "k_p0p03"))
      + "。設定値 → 層の値の比：" + "、".join(f"{k} {v:.3f}" for k, v in conv.items()) + "。\n")
    p("| 組 | J_K | J_K の信号 ÷ 標準偏差 | δφ（範囲比、16〜84%） | δφ [°] | δφ ÷ 下限 | δc（範囲比、16〜84%） | δc [kPa] | δc ÷ 下限 | ΔK*（設定値：φ・c） | ΔK*（層の値：φ・c） | 厳しい方（設定値・層の値） |")
    p("|---|---|---|---|---|---|---|---|---|---|---|---|")
    keep = t62.SENS["K"]
    resK = {}
    for g in ("A", "B", "meas"):
        for lab, w in (("中心差分", keep[0]), ("締まった側", {"k_p0p03": 1 / 0.03, "base": -1 / 0.03}),
                       ("緩い側", {"base": 1 / 0.03, "k_m0p03": -1 / 0.03})):
            t62.SENS["K"] = (w,) + keep[1:]
            r = t62.analyse(tasks(eps, bins, L_MAIN, g), a.boot)
            sk = r["sens"]["K"]
            d, q = sk["d0"] * 0.01, sk["dq"] * 0.01
            nd = [r["joint0"][i] / abs(sk["d0"][i]) for i in range(2)]
            nl = [v * conv[lab] for v in nd]
            resK[(g, lab)] = dict(r=r, need=nd, need_layer=nl)
            p(f"| {GROUPS[g][0]} | {lab} | {sk['sig']['ss']:.2f} | {d[0]:+.3f}（{q[0, 0]:+.3f}〜{q[2, 0]:+.3f}） | {d[0] * 25:+.2f} | "
              f"{abs(d[0]) / r['joint0'][0]:.2f} | {d[1]:+.3f}（{q[0, 1]:+.3f}〜{q[2, 1]:+.3f}） | {d[1] * 30:+.2f} | {abs(d[1]) / r['joint0'][1]:.2f} | "
              f"{nd[0]:.4f}・{nd[1]:.4f} | {nl[0]:.4f}・{nl[1]:.4f} | {min(nd):.4f}・{min(nl):.4f} |")
    t62.SENS["K"] = keep
    p("")
    p("下限（L = 8.125 m、点推定）：" + "；".join(f"{GROUPS[g][0]} φ {resK[(g, '中心差分')]['r']['joint0'][0]:.3f}・c {resK[(g, '中心差分')]['r']['joint0'][1]:.3f}"
                                         for g in ("A", "B", "meas")) + "。\n")
    p("ΔK* の 16〜84%（中心差分、設定値）：" + "；".join(
        f"{GROUPS[g][0]} φ {1 / resK[(g, '中心差分')]['r']['sens']['K']['ratio_q'][2, 0]:.4f}〜{1 / resK[(g, '中心差分')]['r']['sens']['K']['ratio_q'][0, 0]:.4f}・"
        f"c {1 / resK[(g, '中心差分')]['r']['sens']['K']['ratio_q'][2, 1]:.4f}〜{1 / resK[(g, '中心差分')]['r']['sens']['K']['ratio_q'][0, 1]:.4f}"
        for g in ("A", "B", "meas")) + "。\n")

    # 地形の J の向き
    p("地形の J の白色化した cos（L = 8.125 m、組ごと）：\n")
    for g in ("A", "B"):
        Tt = tasks(eps, bins, L_MAIN, g)[1]
        Jk = t62.jx(Tt, "K")
        p(f"- {GROUPS[g][0]}：J_K と J_φ {t62.whiten_cos(Tt, Jk, Tt['J']['φ']):+.2f}、J_K と J_c {t62.whiten_cos(Tt, Jk, Tt['J']['c']):+.2f}、"
          f"J_φ と J_c {t62.whiten_cos(Tt, Tt['J']['φ'], Tt['J']['c']):+.2f}")
    p("")

    if a.part == "all":
        # ---- 3. 収集した点の記録
        p("## 3. 記録（ρ・s の点、走行距離 8.125 m まで）\n")
        episode_table(p, ["base", "rho_m100", "rho_p100", "s_m0p06", "s_p0p06"])

        res = {g: t62.analyse(tasks(eps, bins, L_MAIN, g), a.boot) for g in ("A", "B", "meas")}
        res79 = {(g, L): t62.analyse(tasks(eps, bins, L, g), a.boot) for g in ("A", "B") for L in (7.5, 9.375)}

        # ---- 4. J_s・J_ρ の信号
        p("## 4. J_ρ・J_s（・J_K）の信号（§5 の3条件）\n")
        p("| 組 | L [m] | x | χ² の p | 水増し ÷ F | 信号 ÷ 標準偏差 | 判定 |")
        p("|---|---|---|---|---|---|---|")
        for g in ("A", "B", "meas"):
            for L, r in [(L_MAIN, res[g])] + ([(L, res79[(g, L)]) for L in (7.5, 9.375)] if g != "meas" else []):
                for x in t62.SENS:
                    s = r["sens"][x]["sig"]
                    p(f"| {GROUPS[g][0]} | {L:g} | {x} | {s['p']:.2g} | {s['ratio']:.2f} | {s['ss']:.2f} | {'○' if s['ok'] else '×'} |")
        p("")

        # ---- 5. 偏りの表
        p("## 5. 偏り（L = 8.125 m）\n")
        p("各セルは点推定（16〜84%）。「÷ 下限」は |δθ| ÷ (c, φ) の2つ同時の下限（標本ごとの比の 16〜84%）。\n")
        for g in ("A", "B", "meas"):
            r = res[g]
            p(f"### {GROUPS[g][0]}（下限：φ {r['joint0'][0]:.3f}・c {r['joint0'][1]:.3f}）\n")
            p("| x | Δx | δφ（範囲比） | δφ [°] | δφ ÷ 下限 | δc（範囲比） | δc [kPa] | δc ÷ 下限 |")
            p("|---|---|---|---|---|---|---|---|")
            for x, (w, unit, x0, dxs) in t62.SENS.items():
                if x == "K":
                    continue
                s = r["sens"][x]
                for dx in dxs:
                    cells = []
                    for i, n in enumerate(NAMES):
                        d0, q = s["d0"][i] * dx, s["dq"][:, i] * dx
                        rq = s["ratio_q"][:, i] * dx
                        cells += [f"{d0:+.3f}（{q[0]:+.3f}〜{q[2]:+.3f}）",
                                  f"{d0 * RANGE[n]:+.2f}（{q[0] * RANGE[n]:+.2f}〜{q[2] * RANGE[n]:+.2f}）",
                                  f"{abs(d0) / r['joint0'][i]:.2f}（{rq[0]:.2f}〜{rq[2]:.2f}）"]
                    p(f"| {x} | +{dx:g} {unit} | " + " | ".join(cells) + " |")
            p("")

        # ---- 6. 求める精度
        p("## 6. 偏りが下限と同じになる Δx（求める精度）\n")
        p("Δx* = 下限 ÷ |δθ/Δx|（点推定。括弧は標本ごとの Δx* の 16〜84%）。\n")
        p("| 組 | L [m] | x | φ について | c について | 厳しい方 |")
        p("|---|---|---|---|---|---|")
        for g in ("A", "B", "meas"):
            for L, r in [(L_MAIN, res[g])] + ([(L, res79[(g, L)]) for L in (7.5, 9.375)] if g != "meas" else []):
                for x, (w, unit, x0, dxs) in t62.SENS.items():
                    s = r["sens"][x]
                    cells, vals = [], []
                    for i in range(2):
                        v = r["joint0"][i] / abs(s["d0"][i])
                        q = 1.0 / s["ratio_q"][::-1, i]
                        vals.append(v)
                        cells.append(f"{fmt_need(v, unit, x0 if x in ('ρ', 's') else None)}（{q[0]:.3g}〜{q[2]:.3g}）")
                    p(f"| {GROUPS[g][0]} | {L:g} | {x} | " + " | ".join(cells) + f" | {min(vals):.3g} |")
        p("")

        # ---- 7. s は地形を通して φ を偏らせるか
        p("## 7. s・ρ の J の向き（L = 8.125 m、組A）\n")
        Ts = tasks(eps, bins, L_MAIN, "A")
        for x in ("s", "ρ", "K"):
            p(f"- {x}：" + "；".join(
                f"{lab} " + "、".join(f"{n} {t62.whiten_cos(T, t62.jx(T, x), T['J'][n]):+.2f}" for n in NAMES)
                for lab, T in zip(("力", "地形"), Ts)))
        Tt = Ts[1]
        p(f"- 地形の J_s と J_K の白色化した cos：{t62.whiten_cos(Tt, t62.jx(Tt, 's'), t62.jx(Tt, 'K')):+.2f}")
        p("")
        p("地形の3成分の点ごとの平均（L = 8.125 m の区切り、± は平均の標準誤差）：\n")
        for k in ("s_m0p06", "base", "s_p0p06", "rho_m100", "rho_p100", "k_m0p03", "k_p0p03"):
            m = Tt["X"][k].mean(axis=0)
            se = Tt["X"][k].std(axis=0, ddof=1) / math.sqrt(len(Tt["X"][k]))
            p(f"- {k}（{len(Tt['X'][k])} 本）：" + "、".join(f"{c} {v:.3f}±{e:.3f}" for c, v, e in zip(t61.TOBS, m, se)) + " m³")
        p("")
        p("F の分け方（L = 8.125 m、組A）：分子 Jᵀ Σ⁻¹ J_s の力・地形の分：")
        for lab, T in zip(("力", "地形"), Ts):
            Jm = np.column_stack([T["J"][n] for n in NAMES])
            v = Jm.T @ T["Sinv"] @ t62.jx(T, "s")
            p(f"- {lab}：φ {v[0]:+.1f}、c {v[1]:+.1f}")
        p("")

    text = "\n".join(out)
    print(text)
    if a.report:
        os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
