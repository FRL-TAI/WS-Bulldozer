"""
地形の高さの格子（/sim/terrain_truth、grid_map_msgs/GridMap）から、深さ制御の基準 h0 と
(i) の入力の地形 3 成分（暫定）を作る（T83b8。notes decisions/2026-12-20_debug_soil_truthをT83cの前に消しh0をterrain_truthから求める.md）。

格子は SimInterface._on_terrain の辞書（self.terrain）：
  x (rows,)：行ごとのマスの中心の x（行は x が減る向き）、y (cols,)：列ごとの y（列は y が減る向き）、
  layers["elevation"]・layers["elevation_initial"]：(rows, cols) の高さ [m]（world の z）。
座標は world の FLU（global_pose・edge_* と同じ）。将来は、フィールドの周りの LiDAR を同じ型の格子に変えたものを入れる。

h0（Unity の ground_ahead と同じ点）：刃先の中点から、水平の前方へ H0_AHEAD（0.5 m）の点の elevation を双一次補間する。
  ground_ahead は Unity の TerrainData の高さ（粒子を含まない）を Terrain.SampleHeight で補間した値。
  setup の後・lowering の前は刃の前に粒子がないので、粒子を含む elevation と同じ値になる見込み（段1 で比べる）。

地形 3 成分（Unity の PileVolume と同じ範囲・同じ数え方。マスの中心が長方形に入るものを数える）。
  段1 の 27 本（区切り 12 の平均）では、soil_truth の値に対して vis_net_pos +4.3%・vis_net_neg +2.1%・
  pile_volume_vis_wide −0.3%（中央値）。基準は格子の elevation_initial（setup の後）のまま（決定 2026-12-21 の 3）：
  vis_net_pos / vis_net_neg：刃先の後ろ 16 m 〜 前 3 m・左右 ±3 m で、Σ max(±(elevation − elevation_initial), 0)·A
    Unity は粒子を含む高さ場 hB と、シーンを読み込んだ直後（setup の前）の hB の差。格子は max(hB, 地形の高さ) と、
    setup の後の elevation_initial の差（setup で地形を加工しないエピソードでは同じ）。
  pile_volume_vis_wide：刃先の後ろ 1 m 〜 前 3 m・±2 m で、Σ max(elevation − elevation_initial, 0)·A
    Unity は max(hB, 地形の高さ) − 最初のステップの地形の高さ（setup の前）。
  格子の範囲の外のマスは数えない（変化がない前提。範囲は TerrainFieldPublisher の xMin〜xMax・yMin〜yMax）。
  前方 fwd は機体の向き（global_pose の yaw）を水平にしたもの、左は fwd を 90° 左に回したもの。
"""
import math

import numpy as np

H0_AHEAD = 0.5                    # BladeStatePublisher の aheadDistance [m]
NET_RECT = (-16.0, 3.0, -3.0, 3.0)   # PileVolume の WindowBack・WindowFront・WindowHalf（前方 x0〜x1、左方 y0〜y1）
WIDE_RECT = (-1.0, 3.0, -2.0, 2.0)   # PileVolume の VisWideBack・VisWideFront・VisWideHalf
GRID_COLS = ("vis_net_pos", "vis_net_neg", "pile_volume_vis_wide")


def bilinear(terrain, x, y, layer="elevation"):
    """格子の層を world の (x, y) で双一次補間する。格子の外・NaN を含むときは NaN"""
    xs, ys = terrain["x"], terrain["y"]
    res = terrain["resolution"]
    # 行は x が減る向き：r = (x_0 − x) / res、列も同じ
    r = (xs[0] - x) / res
    c = (ys[0] - y) / res
    r0, c0 = int(math.floor(r)), int(math.floor(c))
    if r0 < 0 or c0 < 0 or r0 + 1 >= len(xs) or c0 + 1 >= len(ys):
        return math.nan
    fr, fc = r - r0, c - c0
    h = terrain["layers"][layer]
    v = ((1 - fr) * (1 - fc) * h[r0, c0] + (1 - fr) * fc * h[r0, c0 + 1]
         + fr * (1 - fc) * h[r0 + 1, c0] + fr * fc * h[r0 + 1, c0 + 1])
    return float(v)


def h0_point(edge_x, edge_y, yaw):
    """h0 を読む点（刃先の中点から前方 H0_AHEAD）"""
    return edge_x + H0_AHEAD * math.cos(yaw), edge_y + H0_AHEAD * math.sin(yaw)


def _rect_mask(terrain, edge_x, edge_y, yaw, rect):
    x0, x1, y0, y1 = rect
    X = terrain["x"][:, None] - edge_x
    Y = terrain["y"][None, :] - edge_y
    c, s = math.cos(yaw), math.sin(yaw)
    lx = X * c + Y * s
    ly = -X * s + Y * c
    return (lx >= x0) & (lx <= x1) & (ly >= y0) & (ly <= y1)


def terrain3(terrain, edge_x, edge_y, yaw):
    """地形 3 成分 (vis_net_pos, vis_net_neg, pile_volume_vis_wide) [m3]"""
    lay = terrain["layers"]
    if "elevation" not in lay or "elevation_initial" not in lay:
        return (math.nan,) * 3
    dh = lay["elevation"].astype(np.float64) - lay["elevation_initial"].astype(np.float64)
    a = terrain["resolution"] ** 2
    m = _rect_mask(terrain, edge_x, edge_y, yaw, NET_RECT)
    d = dh[m]
    if np.isnan(d).any():
        return (math.nan,) * 3
    pos = float(np.clip(d, 0, None).sum() * a)
    neg = float(np.clip(-d, 0, None).sum() * a)
    w = _rect_mask(terrain, edge_x, edge_y, yaw, WIDE_RECT)
    dw = dh[w]
    wide = math.nan if np.isnan(dw).any() else float(np.clip(dw, 0, None).sum() * a)
    return pos, neg, wide


class GridTerrainProbe:
    """terrain_truth が届くたびに、その stamp に最も近い刃先の位置と機体の向きで地形 3 成分を求めて持つ（記録用）。

    刃先の位置は blade_state（50 Hz）の edge_x・edge_y、向きは global_pose の yaw（どちらも受信のたびに履歴に入れる）。
    latest = {"terrain_stamp": 格子の stamp, "vis_net_pos": …, "vis_net_neg": …, "pile_volume_vis_wide": …}
    ep*.csv の列名は、T83b8 段2 より前の soil_truth の地形 3 成分と同じ（出どころは config.json の TERRAIN3_SOURCE）。
    段1 では grid_stamp・grid_vis_net_pos などの名前で、soil_truth の値と並べて記録した。
    """
    HIST = 100   # 刃先の位置の履歴（2 s 分）

    def __init__(self, iface):
        self.iface = iface
        self.hist = []          # (sim_time, edge_x, edge_y, yaw)
        self.latest = self.empty()
        if getattr(iface, "blade_listeners", None) is not None:
            iface.blade_listeners.append(self._on_blade)
        if getattr(iface, "terrain_listeners", None) is not None:
            iface.terrain_listeners.append(self._on_terrain)

    @staticmethod
    def empty():
        return {"terrain_stamp": math.nan, **{c: math.nan for c in GRID_COLS}}

    def reset(self):
        self.hist = []
        self.latest = self.empty()

    def _on_blade(self, b):
        pose = self.iface.pose or {}
        t = b.get("sim_time")
        if t is None or "yaw" not in pose:
            return
        self.hist.append((t, b.get("edge_x", math.nan), b.get("edge_y", math.nan), pose["yaw"]))
        if len(self.hist) > self.HIST:
            del self.hist[0]

    def _on_terrain(self, d):
        if not self.hist:
            return
        t = d["stamp"]
        _, ex, ey, yaw = min(self.hist, key=lambda h: abs(h[0] - t))
        v = terrain3(d, ex, ey, yaw)
        self.latest = {"terrain_stamp": t, **dict(zip(GRID_COLS, v))}
