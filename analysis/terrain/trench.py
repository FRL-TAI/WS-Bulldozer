"""走り終えた後の溝の底を、地形の高さの格子の記録（<名前>_terrain.npz、/sim/terrain_truth）から測る。

置き場所: analysis/terrain/trench.py
2026-12-21 に /sim/height_grid（<名前>_heightgrid.csv）を消したので、溝の底はこちらで測る。
  trench_from_npz(csv_path) → 溝の底 − ground_h0 [m]
    最後の格子の elevation（粒子を含む見える表面）のうち、エピソード座標（走り出しの刃先が原点、向きは走り出しの yaw）で
    |y| < half_width・x0 < x < x1 のマスの中央値。既定は check_t83b.py の _heightgrid.csv での測り方と同じ範囲
    （|y| < 0.7 m・x 2〜15 m）。
    ただし格子は world に固定したマス（0.3125 m）で、_heightgrid.csv はエピソード座標の点なので、マスの置き方が違う。
    dirt_1 の 15 本（T83b8 段2）では、_heightgrid.csv の h_terrain より 0.1〜0.6 cm（平均 0.33 cm）浅く出た。
    前の記録（_heightgrid.csv しかない）と比べるときは、測り方をそろえる。
"""
import numpy as np
import pandas as pd


def trench_from_npz(csv_path, half_width=0.7, x0=2.0, x1=15.0):
    r = pd.read_csv(csv_path)
    h0 = float(r.ground_h0.iloc[0])
    run = r[r.phase == "running"]
    ex, ey, yaw = float(run.edge_x.iloc[0]), float(run.edge_y.iloc[0]), float(run.yaw.iloc[0])
    z = np.load(csv_path[:-4] + "_terrain.npz")
    e = z["elevation"][-1]
    X, Y = np.meshgrid(z["x"], z["y"], indexing="ij")
    dx, dy = X - ex, Y - ey
    lx = dx * np.cos(yaw) + dy * np.sin(yaw)
    ly = -dx * np.sin(yaw) + dy * np.cos(yaw)
    m = (np.abs(ly) < half_width) & (lx > x0) & (lx < x1) & np.isfinite(e)
    return float(np.median(e[m])) - h0
