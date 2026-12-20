"""T83b8 段2：h0 を terrain_truth の格子（h0_grid）に切り替えた後の dirt_1・ex_design_d12_base 15 本（seed 830、t83/h0_switch/base/）を、
T83b 段2（t83/fix_track/、h0 は soil_truth の ground_ahead）の 15 本と並べる（平均 ± 標準偏差）。

1 本ごとに running の行の平均（走行 2〜16 m。check_t83b.py と同じ）：
  depth          刃先の線の深さ [cm]（ground_h0 − edge_z。ground_h0 は前が ground_ahead、後が h0_grid）
  trench         走り終えた後の溝の底 [cm]（高さのグリッド <名前>_heightgrid.csv の最後の時刻、|y| < 0.7 m・x 2〜15 m の
                 地形の高さ − ground_h0 の中央値。check_t83b.py と同じ）
  trench_abs     同じ溝の底の、world の高さ [cm]（h0 の定義によらない）
  F_total_x・F_total_z  刃の力 [kN]（−F、押す側を正）
止める条件：depth・trench の平均が、前と 0.01 m 以上違う。
使い方（WSL、~/frl/projects/pinn/.venv）：
  python analysis/agx242/check_t83b8_switch.py > data/agx242/t83/h0_switch/report_switch.md
"""
import glob
import json
import os

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
os.chdir(ROOT)
SETS = {
    "T83b 段2（ground_ahead）": "data/agx242/t83/fix_track/run_*_t83b_fix_track",
    "T83b8 段2（h0_grid）": "data/agx242/t83/h0_switch/base/run_*_t83b8_switch",
}
QTY = ["depth", "trench", "trench_abs", "ground_h0", "F_total_x", "F_total_z"]


def one(csv):
    r = pd.read_csv(csv)
    h0 = r.ground_h0.iloc[0]
    run = r[(r.phase == "running") & (r.distance >= 2.0)]
    o = {"ground_h0": h0 * 100, "depth": run.depth.mean() * 100,
         "F_total_x": -run.F_total_x.mean() / 1e3, "F_total_z": -run.F_total_z.mean() / 1e3,
         "trench": np.nan, "trench_abs": np.nan}
    g = csv.replace(".csv", "_heightgrid.csv")
    if os.path.exists(g):
        gd = pd.read_csv(g)
        last = gd[gd.sim_time == gd.sim_time.max()]
        c = last[(last.y.abs() < 0.7) & (last.x > 2) & (last.x < 15)].groupby("x").h_terrain.mean()
        o["trench_abs"] = c.median() * 100
        o["trench"] = (c - h0).median() * 100
    return o


rows, ok = {}, {}
for name, pat in SETS.items():
    files = sorted(glob.glob(os.path.join(pat, "ep*_ex_design_d12_base.csv")))
    n_ok = 0
    for p in glob.glob(os.path.join(pat, "episodes.jsonl")):
        n_ok += sum(1 for line in open(p) if json.loads(line).get("status") == "ok")
    ok[name] = (len(files), n_ok)
    rows[name] = pd.DataFrame([one(f) for f in files])

names = list(rows)
print("# T83b8 段2：h0 を格子に切り替えた前後（dirt_1・ex_design_d12_base、seed 830、走行 2〜16 m）\n")
print("| 組 | 記録の本数 | status ok |\n|---|---|---|")
for n, (a, b) in ok.items():
    print(f"| {n} | {a} | {b} |")
print("\n| 量 | " + " | ".join(names) + " | 差（後 − 前） |\n|---|---|---|---|")
a, b = rows[names[0]], rows[names[1]]
for q in QTY:
    unit = " cm" if q in ("depth", "trench", "trench_abs", "ground_h0") else " kN"
    print(f"| {q}{unit} | {a[q].mean():.3f} ± {a[q].std():.3f} | {b[q].mean():.3f} ± {b[q].std():.3f} | {b[q].mean() - a[q].mean():+.3f} |")
stop = [q for q in ("depth", "trench") if abs(b[q].mean() - a[q].mean()) >= 1.0]
print(f"\n止める条件（depth・trench の平均の差 ≥ 1 cm）：{'当たる（' + '・'.join(stop) + '）' if stop else '当たらない'}")
