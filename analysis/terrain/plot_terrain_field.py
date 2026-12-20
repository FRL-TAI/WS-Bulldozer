#!/usr/bin/env python3
"""
地形の高さの格子（<名前>_terrain.npz、T83b6）の図を作る。

  terrain_bars_<start|mid|end>.png : RViz 風の棒の図（マスごとの棒、色は高さ）。機体の位置（global_pose）と刃先の線を重ねる
  terrain_contour_end.png          : 終わりの時刻を上から見た等高線（色は高さ）。刃先の軌跡を重ねる
  terrain_field_3times.png         : 走り始め・途中・終わりの棒の図を並べた 1 枚（地形の場が記録されていく様子）

使い方：python3 analysis/terrain/plot_terrain_field.py <run のフォルダ> --out <図のフォルダ> [--xlim -13 13] [--ylim 2 12]
"""
import argparse
import glob
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pinn"))
import jpfont  # noqa: E402

jpfont.setup()
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import cm, colors  # noqa: E402

LABEL = {"start": "走り始め", "mid": "途中", "end": "終わり"}


def pick_times(df, tg):
    run = df[df["phase"] == "running"]
    return {"start": run["sim_time"].iloc[min(25, len(run) - 1)], "mid": run["sim_time"].iloc[len(run) // 2], "end": tg[-1]}


def state_at(df, t):
    return df.iloc[int(np.argmin(np.abs(df["sim_time"].to_numpy() - t)))]


def draw_bars(ax, z, k, row, sel_x, sel_y, norm, base, title):
    x, y = z["x"][sel_x], z["y"][sel_y]
    e = z["elevation"][k][np.ix_(sel_x, sel_y)]
    X, Y = np.meshgrid(x, y, indexing="ij")
    res = float(z["resolution"])
    w = res * 0.9
    h = np.maximum(e - base, 1e-3)
    col = cm.viridis(norm(e.ravel()))
    ax.bar3d(X.ravel() - w / 2, Y.ravel() - w / 2, np.full(X.size, base), w, w, h.ravel(),
             color=col, shade=True, linewidth=0, zsort="average")
    # 機体（global_pose の点、track_link の原点）と刃先の線
    yaw, bw = row["yaw"], row["blade_width"]
    ex, ey, ez = row["edge_x"], row["edge_y"], row["edge_z"]
    px, py = -np.sin(yaw) * bw / 2, np.cos(yaw) * bw / 2
    ax.plot([ex - px, ex + px], [ey - py, ey + py], [ez + 0.02, ez + 0.02], color="red", lw=3, label="刃先の線", zorder=10)
    # 機体の外形の目安（履帯の接地 2.23 m × 幅 2.6 m の箱の上面、高さ 1.5 m）
    L, W, H = 2.23, 2.6, 1.5
    c, s = np.cos(yaw), np.sin(yaw)
    corners = np.array([[L / 2, W / 2], [L / 2, -W / 2], [-L / 2, -W / 2], [-L / 2, W / 2], [L / 2, W / 2]])
    cx = row["x"] + corners[:, 0] * c - corners[:, 1] * s
    cy = row["y"] + corners[:, 0] * s + corners[:, 1] * c
    for zz in (row["z"], row["z"] + H):
        ax.plot(cx, cy, np.full(5, zz), color="orange", lw=1.5)
    for i in range(4):
        ax.plot([cx[i]] * 2, [cy[i]] * 2, [row["z"], row["z"] + H], color="orange", lw=1.5)
    ax.plot([], [], color="orange", label="機体（global_pose の位置の目安）")
    ax.set_xlabel("x [m]（world）")
    ax.set_ylabel("y [m]")
    ax.set_zlabel("高さ [m]")
    ax.set_title(title)
    ax.set_xlim(x.min(), x.max())
    ax.set_ylim(y.min(), y.max())
    ax.set_zlim(base, base + 2.5)
    ax.set_box_aspect((np.ptp(x), np.ptp(y), 2.5 * 2))
    ax.view_init(elev=32, azim=-120)


def run_label(df, base_path):
    """図の題に入れるエピソードの名前・土・深さを記録から作る（深さは running の目標の深さの中央値）。"""
    name = os.path.basename(base_path)
    parts = name.split("_", 2)
    ep = parts[2] if len(parts) == 3 and parts[0].isdigit() else name
    run = df[df["phase"] == "running"] if "phase" in df else df
    soil = ""
    if "label_c" in df and "label_phi" in df:
        soil = f"c {df['label_c'].iloc[0] / 1000:.1f} kPa・φ {df['label_phi'].iloc[0]:.1f}°・"
    td = run["target_depth"].dropna() if "target_depth" in run else []
    td = td[td > -0.1] if len(td) else td   # 排土板を上げている行（目標が大きく負）を除く
    depth = f"深さ {float(np.median(td)) * 100:.0f} cm" if len(td) else "深さ —"
    return f"{ep}、{soil}{depth}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--out", required=True)
    ap.add_argument("--xlim", type=float, nargs=2, default=[-13.0, 13.0])
    ap.add_argument("--ylim", type=float, nargs=2, default=[3.0, 11.0])
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    npz = sorted(glob.glob(os.path.join(a.run, "*_terrain.npz")))[0]
    base_path = npz[:-len("_terrain.npz")]
    z = np.load(npz)
    df = pd.read_csv(base_path + ".csv")
    tg = z["sim_time"]
    sel_x = (z["x"] >= a.xlim[0]) & (z["x"] <= a.xlim[1])
    sel_y = (z["y"] >= a.ylim[0]) & (z["y"] <= a.ylim[1])
    h_ref = float(np.median(z["elevation_initial"]))
    norm = colors.Normalize(h_ref - 0.15, h_ref + 0.6)
    base = h_ref - 0.3
    times = pick_times(df, tg)

    # 1 時刻ずつ
    for name, t in times.items():
        k = int(np.argmin(np.abs(tg - t)))
        row = state_at(df, tg[k])
        fig = plt.figure(figsize=(11, 6))
        ax = fig.add_subplot(111, projection="3d")
        draw_bars(ax, z, k, row, sel_x, sel_y, norm, base,
                  f"地形の高さの格子（{LABEL[name]}、sim_time {tg[k] - tg[0]:.1f} s、刃先 x = {row['edge_x']:.1f} m）")
        fig.colorbar(cm.ScalarMappable(norm=norm, cmap="viridis"), ax=ax, shrink=0.6, label="高さ [m]")
        ax.legend(loc="upper left")
        fig.savefig(os.path.join(a.out, f"terrain_bars_{name}.png"), dpi=130, bbox_inches="tight")
        plt.close(fig)

    # 3 時刻を並べる
    fig = plt.figure(figsize=(18, 6.5))
    for i, (name, t) in enumerate(times.items()):
        k = int(np.argmin(np.abs(tg - t)))
        row = state_at(df, tg[k])
        ax = fig.add_subplot(1, 3, i + 1, projection="3d")
        draw_bars(ax, z, k, row, sel_x, sel_y, norm, base,
                  f"{LABEL[name]}（{tg[k] - tg[0]:.1f} s、刃先 x = {row['edge_x']:.1f} m）")
        if i == 0:
            ax.legend(loc="upper left", fontsize=8)
    fig.colorbar(cm.ScalarMappable(norm=norm, cmap="viridis"), ax=fig.axes, shrink=0.5, label="高さ [m]", pad=0.02)
    fig.suptitle(f"地形の高さの格子が記録されていく様子（/sim/terrain_truth、{run_label(df, base_path)}）")
    fig.savefig(os.path.join(a.out, "terrain_field_3times.png"), dpi=120, bbox_inches="tight")
    plt.close(fig)

    # 終わりの等高線
    k = len(tg) - 1
    e = z["elevation"][k]
    fig, ax = plt.subplots(figsize=(12, 4.8))
    X, Y = np.meshgrid(z["x"], z["y"], indexing="ij")
    pc = ax.pcolormesh(X, Y, e, cmap="viridis", norm=norm, shading="nearest")
    cs = ax.contour(X, Y, e - h_ref, levels=[-0.10, -0.05, 0.05, 0.2, 0.4], colors="white", linewidths=0.8)
    ax.clabel(cs, fmt=lambda v: f"{v * 100:+.0f} cm", fontsize=8)
    run = df[df["phase"].isin(["lowering", "running", "raising"])]
    ax.plot(run["edge_x"], run["edge_y"], color="red", lw=1.5, label="刃先の中点の軌跡")
    ax.set_xlim(a.xlim)
    ax.set_ylim(a.ylim)
    ax.set_aspect("equal")
    ax.set_xlabel("x [m]（world）")
    ax.set_ylabel("y [m]")
    ax.set_title(f"終わりの時刻の地形（上から、等高線は初期の地面からの差）")
    fig.colorbar(pc, ax=ax, label="高さ [m]", shrink=0.8)
    ax.legend(loc="lower left")
    fig.savefig(os.path.join(a.out, "terrain_contour_end.png"), dpi=130, bbox_inches="tight")
    plt.close(fig)
    print("書いた:", sorted(os.listdir(a.out)))


if __name__ == "__main__":
    main()
