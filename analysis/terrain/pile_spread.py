"""地形の加工で積んだ土が、指定した範囲の外に出ていないかを、地形の高さの格子の記録（<名前>_terrain.npz）から測る（T83b10）。

置き場所: analysis/terrain/pile_spread.py
使い方:
  python3 analysis/terrain/pile_spread.py <記録の CSV> --rect X0 X1 Y0 Y1 [--rect …] [--cone X Y H R …] [--t-max 秒] [--out 図の置き場所]

  - 範囲は setup の指令と同じエピソード座標（setup の時点の刃先の中点が原点、x 前・y 左）。原点と向きは、記録の最初の行
    （lowering の始め）の edge_x・edge_y・yaw で代える（setup から lowering までに刃先は数 cm も動かない見込み）。
  - Unity は、マスの中心がその範囲に入るマスに積む（SoilSimUtils.ForEachCellInRect）。ここでも同じに数える。
  - 足もとの地面の高さ：どの加工の範囲からも 2 m 以上離れたマスの elevation_initial の中央値（平らな地形のため）。
  - 中の体積：範囲に入るマスの Σ (elevation − 足もと)·A。外の体積：範囲から 1 マス（0.3125 m）より離れたマスの
    Σ max(elevation − 足もと, 0)·A（範囲が複数あれば、どの範囲の近くでもないマス。同じ値になる）。
    間の 1 マスの帯は別に数える（縁が崩れて最初に積もる所）。
    円錐の範囲は半径 R の円（外は R + 1 マスより外）。
  - 機体の影響を避けるため、刃先がどれかの範囲の手前 --approach [m]（既定 1.5 m）に来る前の時刻だけを見る（--t-max で上限も付けられる）。
    ただし機体が範囲の外のどこかで土を動かす分（刃先の前の土・溝の土手）は、外の体積に入らないよう、機体の通った帯
    （|y| < 2.0 m かつ x < 刃先 + 2.5 m、エピソード座標）を外の数えから除く。
出力: 時刻ごとの表（標準出力）、断面の図（--out を与えたとき、x 方向・y 方向の中央の断面を時刻ごとに重ねる）。
"""
import argparse
import os

import numpy as np
import pandas as pd

CELL = 0.3125


def local_coords(z, ex, ey, yaw):
    X, Y = np.meshgrid(z["x"], z["y"], indexing="ij")
    dx, dy = X - ex, Y - ey
    return dx * np.cos(yaw) + dy * np.sin(yaw), -dx * np.sin(yaw) + dy * np.cos(yaw)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--rect", nargs=4, type=float, action="append", default=[], metavar=("X0", "X1", "Y0", "Y1"))
    ap.add_argument("--cone", nargs=4, type=float, action="append", default=[], metavar=("X", "Y", "H", "R"))
    ap.add_argument("--approach", type=float, default=1.5, help="刃先がどれかの範囲の手前この距離 [m] に来たら打ち切る")
    ap.add_argument("--t-max", type=float, default=None, help="見る時刻の上限（記録の t、s）")
    ap.add_argument("--out", default=None, help="断面の図の PNG")
    a = ap.parse_args()

    r = pd.read_csv(a.csv)
    ex, ey, yaw = float(r.edge_x.iloc[0]), float(r.edge_y.iloc[0]), float(r.yaw.iloc[0])
    z = np.load(a.csv[:-4] + "_terrain.npz")
    lx, ly = local_coords(z, ex, ey, yaw)
    A = CELL ** 2
    e0 = z["elevation_initial"]

    shapes = []   # (名前, 中, 帯, 外の除外, 指定の体積, 断面の関数)
    for (x0, x1, y0, y1) in a.rect:
        inside = (lx >= x0) & (lx <= x1) & (ly >= y0) & (ly <= y1)
        near = (lx >= x0 - CELL) & (lx <= x1 + CELL) & (ly >= y0 - CELL) & (ly <= y1 + CELL)
        shapes.append(dict(name=f"rect x{x0:g}〜{x1:g} y{y0:g}〜{y1:g}", inside=inside, near=near, x0=x0, x1=x1,
                           y0=y0, y1=y1, yc=(y0 + y1) / 2, xc=(x0 + x1) / 2, front=x0))
    for (cx, cy, h, rad) in a.cone:
        d = np.hypot(lx - cx, ly - cy)
        shapes.append(dict(name=f"cone ({cx:g},{cy:g}) h{h:g} r{rad:g}", inside=d <= rad, near=d <= rad + CELL,
                           x0=cx - rad, x1=cx + rad, yc=cy, xc=cx, front=cx - rad, h=h, r=rad, cx=cx, cy=cy))
    far = np.ones_like(lx, bool)
    for s in shapes:
        x0, x1 = s["x0"], s["x1"]
        dxr = np.maximum(np.maximum(x0 - lx, lx - x1), 0)
        if "r" in s:
            dist = np.hypot(lx - s["cx"], ly - s["cy"]) - s["r"]
        else:
            dyr = np.maximum(np.maximum(s["y0"] - ly, ly - s["y1"]), 0)
            dist = np.hypot(dxr, dyr)
        far &= dist >= 2.0
    ground = float(np.median(e0[far]))
    print(f"記録: {os.path.basename(a.csv)}")
    print(f"原点（最初の行の刃先）world ({ex:.3f}, {ey:.3f})、yaw {np.degrees(yaw):.2f}°、足もとの地面 {ground:+.4f} m"
          f"（範囲から 2 m 以上離れた {int(far.sum())} マスの elevation_initial の中央値）")

    # 見る時刻：刃先がどの範囲の手前 margin [m] に来る前
    t_rec = r.sim_time.to_numpy()
    edx = (r.edge_x - ex) * np.cos(yaw) + (r.edge_y - ey) * np.sin(yaw)
    first_front = min(s["front"] for s in shapes)
    reach = r.sim_time[edx > first_front - a.approach]
    t_stop = float(reach.iloc[0]) if len(reach) else np.inf
    st = z["sim_time"]
    ks = [k for k in range(len(st)) if st[k] < t_stop and (a.t_max is None or st[k] - t_rec[0] <= a.t_max)]
    if not ks:
        raise SystemExit("見る時刻がない")
    print(f"見る時刻：格子 {len(ks)} 枚（記録の始めから {st[ks[0]] - t_rec[0]:.1f}〜{st[ks[-1]] - t_rec[0]:.1f} s。"
          f"刃先が範囲の {a.approach:g} m 手前に来る前）")

    # 機体の通った帯（外の数えから除く）
    def machine_band(k):
        ek = np.interp(st[k], t_rec, edx)
        return (np.abs(ly) < 2.0) & (lx < ek + 2.5)

    any_near = np.zeros_like(lx, bool)   # 外は、どの範囲の近く（範囲 ＋ 1 マス）でもないマス（ほかの山を数えない）
    for s in shapes:
        any_near |= s["near"]

    rows = []
    for s in shapes:
        ins, near = s["inside"], s["near"]
        ring = near & ~ins
        outside = ~any_near
        for k in [None] + ks:
            e = e0 if k is None else z["elevation"][k]
            mb = machine_band(ks[0] if k is None else k)
            dz = e - ground
            rows.append({
                "範囲": s["name"], "時刻": "initial" if k is None else f"{st[k] - t_rec[0]:.1f}",
                "中のマス": int(ins.sum()),
                "中の体積": float(dz[ins].sum() * A),
                "縁の帯の体積": float(np.maximum(dz[ring], 0).sum() * A),
                "外の体積": float(np.maximum(dz[outside & ~mb], 0).sum() * A),
                "中の最大": float(dz[ins].max()), "中の中央値": float(np.median(dz[ins])),
            })
    df = pd.DataFrame(rows)
    pd.set_option("display.width", 200)
    print(df.to_string(index=False, float_format=lambda v: f"{v:.4f}"))

    if a.out:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pinn"))
        import jpfont
        jpfont.setup()
        pick = sorted(set([ks[0], ks[len(ks) // 2], ks[-1]]))
        fig, axes = plt.subplots(len(shapes), 2, figsize=(11, 3.2 * len(shapes)), squeeze=False)
        for i, s in enumerate(shapes):
            for j, (axis, c, lab) in enumerate([("x", s["yc"], "x [m]（y の中央）"), ("y", s["xc"], "y [m]（x の中央）")]):
                ax = axes[i][j]
                sel = (np.abs(ly - c) <= CELL / 2) if axis == "x" else (np.abs(lx - c) <= CELL / 2)
                coord = lx if axis == "x" else ly
                o = np.argsort(coord[sel])
                ax.plot(coord[sel][o], (e0 - ground)[sel][o], "k--", lw=1, label="elevation_initial")
                for k in pick:
                    ax.plot(coord[sel][o], (z["elevation"][k] - ground)[sel][o], lw=1.2, label=f"{st[k] - t_rec[0]:.1f} s")
                if "r" in s:
                    u = np.linspace(-s["r"] * 1.6, s["r"] * 1.6, 200)
                    ctr = s["cx"] if axis == "x" else s["cy"]
                    ax.plot(ctr + u, s["h"] * np.maximum(0, 1 - np.abs(u) / s["r"]), color="0.6", lw=3, alpha=0.5, label="指定の円錐")
                else:
                    lo, hi = (s["x0"], s["x1"]) if axis == "x" else (s["y0"], s["y1"])
                    ax.axvspan(lo, hi, color="0.9", zorder=0, label="指定の範囲")
                ax.set_xlabel(lab)
                ax.set_ylabel("足もとからの高さ [m]")
                ax.set_title(s["name"], fontsize=9)
                ax.grid(alpha=0.3)
                ax.legend(fontsize=7)
        fig.tight_layout()
        fig.savefig(a.out, dpi=130)
        print(f"図: {a.out}")


if __name__ == "__main__":
    main()
