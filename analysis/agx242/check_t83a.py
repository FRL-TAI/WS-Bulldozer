"""T83a：刃の力が AGX 2.42 で 2.37 の約 1.6 倍になる原因の切り分け（手順2）。

dirt_1・ex_design_d12_base の 15 本ずつを、走行の距離 2 m ごとの平均で比べる。
  2.37（参考）：data/design/t61/run_20261213_063229_t61_d12_bpp/ の ex_design_d12_base 15 本
  2.42        ：data/agx242/t83/cause/run_*_t83a_d12_base/ の 15 本
量：
  front_soil_mass        土塊（PRIMARY）の質量 [kg]
  front_soil_mass_deform DEFORM_BACK・RIGHT・LEFT の土塊の質量の和 [kg]（掘削のモードの無効化の確かめ）
  pile_volume_vis_wide   粒子を含む高さ場から求めた刃の前の体積（横の範囲を広げた版）[m³]
  pile_mass_vis_wide     その質量換算 = pile_volume_vis_wide × ρ/s [kg]（ρ = label_rho0、s = label_swell）
  side_spill             横にこぼれた土 [m³]（T57 の定義、heightgrid.features。開始時の格子からの増え、|y| > 1.5 m、
                         x は格子全体 −1〜17 m なので、それまでに通った道の両脇の畝を含む累計）。格子の edge_x で区間に分ける
  F_sep_x, F_total_x     [kN]
1 本ごとに区間の平均をとり、15 本の平均 ± 標準偏差を出す。比は 2.42 の平均 ÷ 2.37 の平均。

使い方（WSL、~/frl/projects/pinn/.venv）：
  python analysis/agx242/check_t83a.py > data/agx242/t83/cause/report_t83a.md
"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "analysis", "screening"))
import heightgrid as hg  # noqa: E402

SETS = {
    "2.37": "data/design/t61/run_20261213_063229_t61_d12_bpp",
    "2.42": "data/agx242/t83/cause/run_*_t83a_d12_base",
}
BIN = 2.0
EDGES = np.arange(0.0, 16.0 + 1e-9, BIN)
QTY = ["front_soil_mass", "front_soil_mass_deform", "pile_volume_vis_wide", "pile_mass_vis_wide", "side_spill", "F_sep_x", "F_total_x",
       # 参考：切り込みと削った量・地形の出入り・貫入抵抗
       "depth", "cut_volume", "pile_volume_vis", "vis_net_pos", "vis_net_neg", "F_pen_x", "F_total_z", "speed", "slip_ratio",
       # 参考：刃の前の土の質量（粒子・動く土）と、地形の高さ場の分
       "pile_mass_particle", "pile_vol_terrain", "pile_vol_dynamic", "dyn_mass_particle_total", "dyn_mass_particle_near", "dyn_mass_total", "pile_volume"]
KN = {"F_sep_x", "F_total_x", "F_pen_x", "F_total_z"}


def ok_episodes(run):
    st = {}
    p = os.path.join(run, "episodes.jsonl")
    if os.path.exists(p):
        for line in open(p):
            r = json.loads(line)
            st[r.get("file", "")] = r.get("status")
    return st


def per_episode(csv):
    d = pd.read_csv(csv).copy()
    rho, s = float(d["label_rho0"].iloc[0]), float(d["label_swell"].iloc[0])
    d["pile_mass_vis_wide"] = d["pile_volume_vis_wide"] * rho / s
    r = d[(d["phase"] == "running") & (d["distance"] >= 0) & (d["distance"] < EDGES[-1])].copy()
    r["bin"] = np.digitize(r["distance"], EDGES) - 1
    out = r.groupby("bin")[[q for q in QTY if q != "side_spill"]].mean()
    for q in KN:
        out[q] = out[q] / 1000.0
    # 横にこぼれた土：格子の時刻ごとに求め、その時刻の刃先の位置（距離）で区間に分ける
    gpath = csv.replace(".csv", "_heightgrid.csv")
    side = {}
    if os.path.exists(gpath) and os.path.getsize(gpath) > 0:
        grids = hg.load(gpath)
        g0 = next((g for (_, ph, _, _, g) in grids if ph in ("lowering", "running")), None)
        # 格子の sim_time はエピソードの CSV と時計が違う（2.37 で約 46 s ずれる）ので、格子の刃先の位置 edge_x
        # （エピソード座標、setup 時の刃先が 0）で区間に分ける。走行の距離とほぼ同じ。
        vals = {}
        for (t, ph, ex, ey, g) in grids:
            if ph != "running" or g0 is None:
                continue
            b = int(np.digitize(ex, EDGES) - 1)
            if 0 <= b < len(EDGES) - 1:
                vals.setdefault(b, []).append(hg.features(g, 0.0, ex, g_start=g0)["side_spill"])
        side = {b: float(np.mean(v)) for b, v in vals.items()}
    out["side_spill"] = pd.Series(side)
    return out, rho, s


def collect(pattern):
    runs = sorted(glob.glob(os.path.join(ROOT, pattern)))
    eps, rs = [], set()
    for run in runs:
        st = ok_episodes(run)
        for f in sorted(glob.glob(os.path.join(run, "ep*_ex_design_d12_base.csv"))):
            if st.get(os.path.basename(f)) != "ok":  # 書き終わっていない・NG の本は使わない
                continue
            o, rho, s = per_episode(f)
            eps.append(o)
            rs.add((rho, s))
    return eps, rs


def main():
    res, info = {}, {}
    for k, pat in SETS.items():
        eps, rs = collect(pat)
        info[k] = (len(eps), sorted(rs))
        cube = pd.concat({i: e for i, e in enumerate(eps)}, names=["ep", "bin"])
        res[k] = cube
    print("# T83a 2 m ごとの平均（15 本の平均 ± 標準偏差）\n")
    for k, (n, rs) in info.items():
        print(f"- {k}：{n} 本、ρ・s = {', '.join(f'{r:g}・{s:g}' for r, s in rs)}（質量換算 × ρ/s）")
    print()
    for q in QTY:
        unit = "kN" if q in KN else ("m³" if "volume" in q or q in ("side_spill", "vis_net_pos", "vis_net_neg", "pile_vol_terrain", "pile_vol_dynamic") else ("m" if q == "depth" else ("m/s" if q == "speed" else ("-" if q == "slip_ratio" else "kg"))))
        print(f"## {q} [{unit}]\n")
        print("| 区間 [m] | 2.37 | 2.42 | 比 2.42/2.37 |")
        print("|---|---|---|---|")
        for b in range(len(EDGES) - 1):
            cells = []
            means = {}
            for k in SETS:
                v = res[k][q].xs(b, level="bin").dropna() if b in res[k].index.get_level_values("bin") else pd.Series(dtype=float)
                means[k] = v.mean() if len(v) else np.nan
                cells.append(f"{v.mean():.4g} ± {v.std(ddof=1):.2g}（{len(v)}）" if len(v) else "—")
            ratio = means["2.42"] / means["2.37"] if np.isfinite(means["2.37"]) and means["2.37"] != 0 else np.nan
            print(f"| {EDGES[b]:g}〜{EDGES[b+1]:g} | {cells[0]} | {cells[1]} | {ratio:.3g} |")
        print()


if __name__ == "__main__":
    main()
