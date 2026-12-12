"""
高さのグリッド（Unity の HeightGridProbe、<名前>_heightgrid.csv。T57）を読み、盛土の形の特徴量を求める。

置き場所: analysis/screening/heightgrid.py（T56 の解析から import して使う）

格子の列：sim_time, phase, edge_x, edge_y, x, y, h_vis, h_terrain
  座標はエピソード座標系（setup 時の刃先の中点が原点、x が前方、y が左方）[m]。高さはワールドの高さ [m]。
  edge_x, edge_y はその時点の刃先の中点。格子は x −1〜17 m、y ±2.5 m、0.3125 m おき（既定）。

高さの基準 h0：盛土を積む前の平らな地面の高さ。エピソードの CSV の ground_h0（刃先の 0.5 m 前で測った地面）を使う。

形の特徴量（定義。notes の T57 の報告にも書く）：
  peak_height  刃の前の最大の高さ [m]：
               刃先の後ろ back（排土板の上端の水平位置。既定 0.5 m）〜前 FRONT（2.0 m）、|y| ≤ HALF（1.48 m）の格子の
               max(h_vis − h0)。範囲は V_pile・pile_volume_vis と同じ。
  front_slope  前面の傾き [-]（上がり ÷ 水平距離）：
               中央の帯 |y| ≤ CORE（1.0 m）で、x ごとに h_vis − h0 の平均をとった縦断面を作る。
               刃先の後ろ back 〜 前 SEARCH（3.0 m）で最大の点を頂点 (x_p, h_p) とし、
               頂点より前で初めて TOE（0.02 m）を下回る x を前の裾 x_t とする。front_slope = h_p ÷ (x_t − x_p)。
               裾が格子の前の端までに見つからなければ NaN。角度は atan(front_slope)。
  side_spill   横にこぼれた土 [m³]：
               |y| > SIDE（1.5 m）の格子で、開始時の格子からの h_vis の増え max(h_vis − h_vis(開始時), 0) を足し、マスの面積を掛けた値。
               x は格子全体（−1〜17 m）。左右の合計と、左・右の別も返す。
  side_spill_max  同じ格子での増えの最大 [m]。
補助：
  box_volume   peak_height と同じ範囲の Σ max(h_vis − h0, 0)·step²（pile_volume_vis と照らし合わせる量）[m³]
"""
import numpy as np
import pandas as pd

FRONT = 2.0      # 刃先の前の範囲 [m]（V_pile と同じ）
HALF = 1.48      # 横の範囲 ±[m]（V_pile と同じ）
CORE = 1.0       # 前面の傾きの縦断面に使う中央の帯 ±[m]
SEARCH = 3.0     # 頂点を探す、刃先の前の範囲 [m]
TOE = 0.02       # 前の裾の高さのしきい値 [m]
SIDE = 1.5       # 横にこぼれた土の範囲 |y| > SIDE [m]


def load(path):
    """高さのグリッドの CSV を読む。戻り値：時刻ごとの格子のリスト [(sim_time, phase, edge_x, edge_y, 格子の DataFrame)]"""
    df = pd.read_csv(path)
    out = []
    for t, g in df.groupby("sim_time", sort=True):
        r = g.iloc[0]
        out.append((float(t), str(r["phase"]), float(r["edge_x"]), float(r["edge_y"]), g.reset_index(drop=True)))
    return out


def step_of(g):
    xs = np.unique(np.round(g["x"].to_numpy(), 5))
    return float(np.median(np.diff(xs))) if len(xs) > 1 else float("nan")


def box_volume(g, h0, edge_x, back=0.5, front=FRONT, half=HALF, col="h_vis"):
    st = step_of(g)
    m = (g["x"] >= edge_x - back) & (g["x"] <= edge_x + front) & (g["y"].abs() <= half)
    return float(np.clip(g.loc[m, col] - h0, 0, None).sum() * st * st)


def features(g, h0, edge_x, g_start=None, back=0.5):
    st = step_of(g)
    d = g.assign(dh=g["h_vis"] - h0)
    box = (d["x"] >= edge_x - back) & (d["x"] <= edge_x + FRONT) & (d["y"].abs() <= HALF)
    peak = float(d.loc[box, "dh"].max()) if box.any() else float("nan")
    # 前面の傾き
    prof = d[d["y"].abs() <= CORE].groupby("x")["dh"].mean().sort_index()
    win = prof[(prof.index >= edge_x - back) & (prof.index <= edge_x + SEARCH)]
    slope = xp = xt = float("nan")
    if len(win):
        xp = float(win.idxmax()); hp = float(win.max())
        ahead = prof[prof.index > xp]
        below = ahead[ahead < TOE]
        if len(below) and hp > TOE:
            xt = float(below.index[0])
            slope = hp / (xt - xp)
    out = dict(peak_height=peak, front_slope=slope, front_angle_deg=float(np.degrees(np.arctan(slope))) if np.isfinite(slope) else float("nan"),
               peak_x=xp, toe_x=xt, box_volume=float(np.clip(d.loc[box, "dh"], 0, None).sum() * st * st))
    if g_start is not None:
        m = g[["x", "y", "h_vis"]].merge(g_start[["x", "y", "h_vis"]], on=["x", "y"], suffixes=("", "_0"))
        inc = np.clip(m["h_vis"] - m["h_vis_0"], 0, None)
        side = m["y"].abs() > SIDE
        out.update(side_spill=float(inc[side].sum() * st * st),
                   side_spill_left=float(inc[side & (m["y"] > 0)].sum() * st * st),
                   side_spill_right=float(inc[side & (m["y"] < 0)].sum() * st * st),
                   side_spill_max=float(inc[side].max()) if side.any() else float("nan"))
    return out


def grid_array(g, col="h_vis"):
    """格子を 2 次元の配列（行 = y、列 = x）にする。戻り値：(xs, ys, Z)"""
    p = g.pivot_table(index="y", columns="x", values=col)
    return p.columns.to_numpy(), p.index.to_numpy(), p.to_numpy()
