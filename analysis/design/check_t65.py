#!/usr/bin/env python3
"""T65：lowering を飛ばす問題の修正（案A：runner、案B：Unity）の確かめ。

1. T65 の記録（data/design/t65、12 cm の k_p0p03・rho_p100）で、lowering の行数・時間、
   高さのグリッド・締固めの記録の有無、グリッドの最初の phase を数える。
2. 走行の最初の 1 m（phase running、distance ≤ 1.0 m）の力（−F_x・−F_z・drive・lift・tilt）と深さの平均を、
   T61〜T63 の同じ点の正常な記録（lowering あり）と比べる（差 ÷ 標準誤差、Welch）。
   参考として、lowering 0 の記録（今の不具合の記録）も並べる。
3. 8.125 m までの深さのずれの 95% 点と失速の割合。

使い方：python3 analysis/design/check_t65.py [--out data/design/t65/check_t65.md]
"""
import argparse
import glob
import math
import os
import re

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
R_SPROCKET = 0.352
CH = {
    "Fx [kN]": lambda r: -r["F_total_x"] / 1e3,
    "Fz [kN]": lambda r: -r["F_total_z"] / 1e3,
    "drive [kN]": lambda r: (r["right_track_effort"] + r["left_track_effort"]) / R_SPROCKET / 1e3,
    "lift [kN]": lambda r: r["lift_joint_effort"] / 1e3,
    "tilt [kN]": lambda r: r["tilt_joint_effort"] / 1e3,
    "depth [cm]": lambda r: r["depth"] * 100,
}
POINTS = ("k_p0p03", "rho_p100")
L_END = 8.125


def episodes(task):
    for run in sorted(glob.glob(os.path.join(ROOT, "data", "design", task, "run_*d12*"))):
        for f in sorted(glob.glob(os.path.join(run, "ep*_ex_design_d12_*.csv"))):
            if f.endswith(("_heightgrid.csv", "_compaction.csv")):
                continue
            m = re.match(r"ep(\d+)_ex_design_d12_(.+)\.csv", os.path.basename(f))
            yield task, os.path.basename(run), int(m.group(1)), m.group(2), f


def summarize(task, run, idx, pt, f):
    df = pd.read_csv(f)
    df = df[df["phase"] != "reloading"]
    low = df[df["phase"] == "lowering"]
    run_rows = df[df["phase"] == "running"]
    g = f[:-4] + "_heightgrid.csv"
    g_snaps, g_first = 0, None
    if os.path.exists(g) and os.path.getsize(g) > 0:   # 届かなかった記録は 0 バイト
        gd = pd.read_csv(g, usecols=["sim_time", "phase"])
        if len(gd):
            snaps = gd.drop_duplicates("sim_time")
            g_snaps, g_first = len(snaps), snaps["phase"].iloc[0]
    c = f[:-4] + "_compaction.csv"
    first = run_rows[run_rows["distance"] <= 1.0]
    sel = run_rows[run_rows["distance"] <= L_END]
    fw = sel[sel["cmd_vx"] > 0.05] if "cmd_vx" in sel.columns else sel
    rec = dict(task=task, run=run, idx=idx, pt=pt,
               n_lowering=len(low),
               lower_time=float(low["sim_time"].iloc[-1] - low["sim_time"].iloc[0]) if len(low) > 1 else 0.0,
               lower_err_end=float(abs(low["depth"].iloc[-1] - low["target_depth"].iloc[-1]) * 100) if len(low) else math.nan,
               grid_snaps=g_snaps, grid_first=g_first,
               compaction=os.path.exists(c) and os.path.getsize(c) > 0,
               dev95=float(np.percentile(np.abs(sel["depth"] - sel["target_depth"]), 95) * 100) if len(sel) else math.nan,
               stall=float((fw["v_forward"] < 0.2 * fw["cmd_vx"]).mean()) if len(fw) and "v_forward" in fw.columns else math.nan)
    for k, fn in CH.items():
        rec[k] = float(fn(first).mean()) if len(first) else math.nan
    return rec


def welch(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 2 or len(b) < 2:
        return math.nan
    se = math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
    return (a.mean() - b.mean()) / se if se > 0 else math.nan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "design", "t65", "check_t65.md"))
    a = ap.parse_args()
    new = [summarize(*e) for e in episodes("t65") if e[3] in POINTS]
    old = [summarize(*e) for t in ("t61", "t62", "t63") for e in episodes(t) if e[3] in POINTS]
    N, O = pd.DataFrame(new), pd.DataFrame(old)
    L = ["# T65 lowering を飛ばす問題の修正の確かめ", ""]
    if N.empty:
        L.append("T65 の記録がありません。")
    else:
        L += ["## 1. T65 の記録（エピソードごと）", "",
              "| run | ep | 点 | lowering の行数 | lowering の時間 [s] | 抜けたときの深さのずれ [cm] | グリッド（回）・最初の phase | 締固めの記録 | 深さのずれ 95% 点 [cm] | 失速の行 |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for r in new:
            L.append(f"| {r['run'][-12:]} | {r['idx']} | {r['pt']} | {r['n_lowering']} | {r['lower_time']:.2f} | {r['lower_err_end']:.2f} | "
                     f"{r['grid_snaps']}・{r['grid_first']} | {'あり' if r['compaction'] else 'なし'} | {r['dev95']:.2f} | {r['stall']*100:.1f}% |")
        L += ["", f"- lowering 0 行：{int((N['n_lowering'] == 0).sum())} 本、グリッドなし：{int((N['grid_snaps'] == 0).sum())} 本（{len(N)} 本中）",
              f"- lowering の時間が 5 s（LOWER_TIMEOUT）以上：{int((N['lower_time'] >= 4.95).sum())} 本"]
    L += ["", "## 2. 走行の最初の 1 m の平均（点ごと、平均 ± 標準偏差）", "",
          "T65 は修正後の記録。旧・正常は T61〜T63 の lowering ありの記録、旧・lowering 0 は不具合の記録（参考）。差 ÷ 標準誤差は Welch。旧・すべては旧・正常と旧・lowering 0 を合わせたもの（旧・正常の本数が少ない点があるため）。", ""]
    for pt in POINTS:
        L += [f"### {pt}", "", "| 量 | T65 | 旧・正常 | 旧・lowering 0（参考） | 差 ÷ 標準誤差（T65 − 旧・正常） | 差 ÷ 標準誤差（T65 − 旧・すべて） |", "|---|---|---|---|---|---|"]
        n = N[N["pt"] == pt] if not N.empty else N
        on = O[(O["pt"] == pt) & (O["n_lowering"] > 0)]
        o0 = O[(O["pt"] == pt) & (O["n_lowering"] == 0)]
        fmt = lambda d, k: f"{d[k].mean():.3f} ± {d[k].std(ddof=1):.3f}（{len(d)}）" if len(d) else "—"
        for k in CH:
            L.append(f"| {k} | {fmt(n, k) if len(n) else '—'} | {fmt(on, k)} | {fmt(o0, k)} | "
                     f"{welch(n[k], on[k]) if len(n) else math.nan:+.2f} | "
                     f"{welch(n[k], O[O['pt'] == pt][k]) if len(n) else math.nan:+.2f} |")
        L.append("")
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    open(a.out, "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
