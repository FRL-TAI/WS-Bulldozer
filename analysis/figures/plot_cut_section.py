#!/usr/bin/env python3
"""作業1〜3 の断面図をスライド用に描く。

記録済みの CSV（ex_ident_*_base）の刃先の深さ depth を走行距離 distance ごとに
まとめ（中央値）、「元の地面」と「削った後の底」を断面図として描く。
作業3（pile_push）では、走行前に置いた土の山の形も、前方の地面の高さの列
（ground_vis_* → ground_terrain_* → ground_profile_* の順に探す）から復元して描く。
列がない古い記録だけのときは、--pile の寸法で長方形として描く。

使い方（ws-bulldozer のルートで）:
  python3 analysis/figures/plot_cut_section.py flat_cut       --out fig_task1.png
  python3 analysis/figures/plot_cut_section.py flat_piecewise --out fig_task2.png
  python3 analysis/figures/plot_cut_section.py pile_push      --out fig_task3.png
"""
import argparse
import glob
import os
import sys

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

DEFAULT_GLOB = {
    "flat_cut": "data/phase1/flat_cut/run_*/ep*_ex_ident_flat_cut_base*.csv",
    "flat_piecewise": "data/phase1/flat_piecewise/run_*/ep*_ex_ident_flat_piecewise_base*.csv",
    "pile_push": "data/phase1/*pile_push/run_*/ep*_ex_ident_pile_push_base*.csv",
}
# 前方の高さの列の距離 [cm]。25・50 cm は排土板の前にたまる土（粒子）を拾うので使わない
AHEAD = [75, 100, 125, 150, 175, 200]
TITLE = {"flat_cut": "作業1：一定切削", "flat_piecewise": "作業2：深さを変える切削"}


def pick_jp_font():
    """日本語フォントがあれば使う。なければ None（ラベルを英語にする）。"""
    for name in ("Noto Sans CJK JP", "Noto Sans JP", "IPAexGothic", "IPAGothic",
                 "TakaoGothic", "Yu Gothic", "Meiryo", "MS Gothic"):
        if any(f.name == name for f in font_manager.fontManager.ttflist):
            plt.rcParams["font.family"] = name
            return name
    return None


def load(files, step):
    rows = []
    for f in files:
        d = pd.read_csv(f, usecols=lambda c: c in ("distance", "depth", "phase"))
        if "phase" in d:
            d = d[d["phase"] == "running"]
        d = d.dropna(subset=["distance", "depth"])
        d["bin"] = (d["distance"] / step).round() * step
        rows.append(d.groupby("bin")["depth"].median())
    if not rows:
        sys.exit("CSV が見つからない。--glob でパスを指定してください。")
    df = pd.concat(rows, axis=1)
    return df.index.values, df.median(axis=1).values * 100.0  # [m], [cm]


def load_pile(files, step):
    """前方の地面の高さの列から、走行前の土の山の形（元の地面からの高さ [cm]）を復元する。

    各点（刃先の位置 distance + 前方の距離）について、その点を最初に見た行の値を使う
    （排土板が触れる前の形）。ファイルごとに求めて、中央値をとる。
    """
    profs = []
    for f in files:
        head = pd.read_csv(f, nrows=0).columns
        prefix = next((p for p in ("ground_vis_", "ground_terrain_", "ground_profile_")
                       if f"{p}200cm" in head), None)
        if prefix is None or "ground_h0" not in head:
            continue
        cols = [f"{prefix}{k:03d}cm" for k in AHEAD]
        d = pd.read_csv(f, usecols=["distance", "ground_h0"] + cols).dropna()
        pts = []
        for k, c in zip(AHEAD, cols):
            pts.append(pd.DataFrame({"row": d.index, "x": d["distance"] + k / 100.0,
                                     "h": (d[c] - d["ground_h0"]) * 100.0}))
        p = pd.concat(pts)
        p["bin"] = (p["x"] / step).round() * step
        first = p.sort_values("row").groupby("bin")["h"].first()
        profs.append(first)
        print(f"  pile: {os.path.basename(f)}  ({prefix}*)")
    if not profs:
        return None
    df = pd.concat(profs, axis=1)
    return df.index.values, df.median(axis=1).values


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task", choices=list(DEFAULT_GLOB))
    ap.add_argument("--glob", help="CSV のパターン（既定は基準の記録）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--step", type=float, default=0.1, help="距離のまとめ幅 [m]")
    ap.add_argument("--width", type=float, default=6.0, help="図の幅 [inch]")
    ap.add_argument("--height", type=float, default=1.8, help="図の高さ [inch]")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--pile", type=float, nargs=3, default=[3.0, 2.0, 0.3],
                    metavar=("X_P", "L_P", "H_P"),
                    help="作業3 で高さの列がないときに描く山の位置・長さ・高さ [m]")
    a = ap.parse_args()

    files = sorted(glob.glob(a.glob or DEFAULT_GLOB[a.task]))
    print(f"{len(files)} files")
    x, depth = load(files, a.step)

    jp = pick_jp_font()
    lab = (dict(x="走行距離 [m]", y="高さ [cm]", ground="元の地面", cut="削った土",
                go="進行方向") if jp else
           dict(x="Distance [m]", y="Height [cm]", ground="Original ground", cut="Cut soil",
                go="Travel"))
    lab["pile"] = "置いた土の山" if jp else "Pre-placed pile"
    if not jp:
        print("日本語フォントがないため、ラベルを英語にした（スライド側で文字を足してください）")

    L = x.max()
    fig, ax = plt.subplots(figsize=(a.width, a.height))
    floor = -depth
    ybot = min(-16, floor.min() - 3)
    ytop = 4
    pile = None
    if a.task == "pile_push":
        pile = load_pile(files, a.step)
        if pile is None:
            xp, lp, hp = a.pile
            print("高さの列がある記録がないため、--pile の寸法で長方形を描いた")
            px = np.array([xp, xp, xp + lp, xp + lp])
            ph = np.array([0, hp, hp, 0]) * 100.0
        else:
            px, ph = pile
            ph = np.where((px >= 0) & (ph > 0.5), ph, 0.0)
        ax.fill_between(px, 0, ph, color="#d9b98c", edgecolor="#8a6a45", lw=1,
                        label=lab["pile"], zorder=3)
        ybot = -10
        ytop = ph.max() + 8
    # 削った後の地山（茶）と、削った土（薄い色）
    xs = np.concatenate([[x.min() - 0.5, x.min()], x, [L, L + 0.5]])
    fl = np.concatenate([[0, 0], floor, [0, 0]])
    ax.fill_between(xs, ybot, fl, color="#a0785a", lw=0)
    ax.fill_between(x, floor, 0, color="#e8d5b5", hatch="///", edgecolor="#b89b74", lw=0,
                    label=lab["cut"])
    ax.plot([xs[0], xs[-1]], [0, 0], "--", color="#555555", lw=1, label=lab["ground"])
    ax.plot(x, floor, color="#5a3d28", lw=1.5)

    # 区間ごとの平均の深さを書き込む（作業2 は 3 区間、作業1 は全体）
    edges = np.linspace(x.min(), L, 4) if a.task == "flat_piecewise" else np.array([x.min(), L])
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (x >= lo) & (x <= hi)
        mid = 0.5 * (lo + hi)
        ytxt = floor[m].mean() / 2 if a.task != "pile_push" else floor[m].mean() - 4
        ax.text(mid if a.task != "pile_push" else L * 0.75, ytxt,
                f"{np.mean(depth[m]):.0f} cm", ha="center", va="center", fontsize=11,
                color="#3a2a1a" if a.task != "pile_push" else "#ffffff")

    ya = ytop - 1.8
    ax.annotate("", xy=(L * 0.97, ya), xytext=(L * 0.80, ya),
                arrowprops=dict(arrowstyle="->", lw=1.5, color="#333333"))
    ax.text(L * 0.79, ya, lab["go"], ha="right", va="center", fontsize=10)

    ax.set_xlim(xs[0], xs[-1])
    ax.set_ylim(ybot, ytop)
    ax.set_xlabel(lab["x"])
    ax.set_ylabel(lab["y"])
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper left", fontsize=8, frameon=False, ncol=2)
    fig.tight_layout()
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    fig.savefig(a.out, dpi=a.dpi, transparent=True)
    print("saved", a.out)


if __name__ == "__main__":
    main()