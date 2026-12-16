"""T83b 段2：直す前（T83a、t83/cause/）・刃先の線だけ直した（t83/fix_edge/）・履帯も直した（t83/fix_track/）の
dirt_1・ex_design_d12_base（seed 830）を、15 本ずつ平均 ± 標準偏差で並べる。

1 本ごとに running の行の平均（走行 2〜16 m。走り出しの 2 m は山が育つ途中なので除く）をとり、15 本で平均 ± 標準偏差。
量：
  F_total_x・F_sep_x・F_pen_x・F_total_z  刃の力 [kN]（−F の向き、押す側を正）
  front_soil_mass   土塊の質量 [kg]
  depth             刃先の線の深さ [cm]（ground_h0 − edge_z）
  trench            走り終えた後の溝の底 [cm]（高さのグリッドの最後の時刻、|y| < 0.7 m・x 2〜15 m の地形の高さ − ground_h0 の中央値）
  pitch             [deg]
  blade_alpha_deg   刃先の線と上端の線を結ぶ弦の角度 [deg]
  lift_joint_effort lift の関節の力 [kN]
  track_effort      左右の起動輪の力の和 [kN·m]（right_track_effort + left_track_effort）
  track_force       track_effort ÷ 起動輪の半径（config.SPROCKET_RADIUS 0.352 m）[kN]：牽引力の目安
  slip_ratio        滑り率（記録の列）
  sinkage           vis_net_neg の最後の値 [m³]（道すじ全体で下がった体積。削った溝を含むので、履帯の沈下だけではない）
  track_sink        走り終えた後の、履帯の帯（|y| 0.6〜1.15 m）と 2 本の履帯の間（|y| < 0.4 m）の地形の高さの差 [cm]
                    （x 3〜12 m。履帯は削った溝の底を走るので、溝の底に対する履帯の沈下。格子の y は 0.3125 m おき）
  speed_ratio       speed ÷ cmd_vx
  stall             speed < 0.05 m/s の行の割合（止まり）
使い方（WSL、~/frl/projects/pinn/.venv）：
  python analysis/agx242/check_t83b.py > data/agx242/t83/report_t83b.md
"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
os.chdir(ROOT)
SPROCKET_RADIUS = 0.352
SETS = {
    "直す前（T83a）": "data/agx242/t83/cause/run_*_t83a_d12_base",
    "刃先の線だけ": "data/agx242/t83/fix_edge/run_*_t83b_fix_edge",
    "履帯も": "data/agx242/t83/fix_track/run_*_t83b_fix_track",
}
QTY = ["F_total_x", "F_sep_x", "F_pen_x", "F_total_z", "front_soil_mass", "depth", "trench", "pitch", "blade_alpha_deg",
       "lift_joint_effort", "track_effort", "track_force", "slip_ratio", "sinkage", "track_sink", "speed_ratio", "stall"]


def one(csv):
    r = pd.read_csv(csv)
    h0 = r.ground_h0.iloc[0]
    run = r[(r.phase == "running") & (r.distance >= 2.0)]
    o = {}
    for k in ("F_total_x", "F_sep_x", "F_pen_x", "F_total_z"):
        o[k] = -run[k].mean() / 1e3
    o["front_soil_mass"] = run.front_soil_mass.mean()
    o["depth"] = run.depth.mean() * 100
    o["pitch"] = np.degrees(run.pitch.mean()) if run.pitch.abs().max() < 1.0 else run.pitch.mean()
    o["blade_alpha_deg"] = run.blade_alpha_deg.mean()
    o["lift_joint_effort"] = run.lift_joint_effort.mean() / 1e3
    te = run.right_track_effort + run.left_track_effort
    o["track_effort"] = te.mean() / 1e3
    o["track_force"] = te.mean() / SPROCKET_RADIUS / 1e3
    o["slip_ratio"] = run.slip_ratio.mean()
    o["sinkage"] = r.vis_net_neg.dropna().iloc[-1]
    o["speed_ratio"] = (run.speed / run.cmd_vx).mean()
    o["stall"] = (run.speed < 0.05).mean()
    g = csv.replace(".csv", "_heightgrid.csv")
    o["trench"] = np.nan
    o["track_sink"] = np.nan
    if os.path.exists(g):
        gd = pd.read_csv(g)
        last = gd[gd.sim_time == gd.sim_time.max()]
        c = last[(last.y.abs() < 0.7) & (last.x > 2) & (last.x < 15)].groupby("x").h_terrain.mean() - h0
        o["trench"] = c.median() * 100
        mid = last[(last.x > 3) & (last.x < 12)]
        o["track_sink"] = (mid[(mid.y.abs() > 0.6) & (mid.y.abs() < 1.15)].h_terrain.mean()
                           - mid[mid.y.abs() < 0.4].h_terrain.mean()) * 100
    return o


rows, ok = {}, {}
for name, pat in SETS.items():
    files = sorted(glob.glob(os.path.join(pat, "ep*_ex_design_d12_base.csv")))
    stat = {}
    for p in glob.glob(os.path.join(pat, "episodes.jsonl")):
        for line in open(p):
            e = json.loads(line)
            stat[e.get("index", e.get("episode_index", len(stat)))] = e.get("status")
    ok[name] = (len(files), sum(1 for s in stat.values() if s == "ok"))
    if files:
        rows[name] = pd.DataFrame([one(f) for f in files])

print("# T83b 段2：直す前・刃先の線だけ・履帯も（dirt_1・ex_design_d12_base、seed 830、走行 2〜16 m）\n")
print("| 組 | 記録の本数 | status ok |\n|---|---|---|")
for n, (a, b) in ok.items():
    print(f"| {n} | {a} | {b} |")
print()
names = list(rows)
print("| 量 | " + " | ".join(names) + " |" + "".join(" 比（" + n + " ÷ 直す前） |" for n in names[1:]))
print("|---|" + "---|" * (len(names) + len(names) - 1))
base = rows[names[0]]
for q in QTY:
    cells = [f"{rows[n][q].mean():.4g} ± {rows[n][q].std():.2g}" for n in names]
    ratio = [f"{rows[n][q].mean() / base[q].mean():.2f}" if base[q].mean() not in (0,) and np.isfinite(base[q].mean()) else "—" for n in names[1:]]
    print(f"| {q} | " + " | ".join(cells) + " | " + " | ".join(ratio) + " |")
