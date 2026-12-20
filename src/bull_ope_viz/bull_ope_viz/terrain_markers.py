"""
地形の高さの格子（/d37pxi_24/soil_state、grid_map_msgs/GridMap）を、マスごとの棒（visualization_msgs/MarkerArray）にする（T83b6）。

棒：マスの中心に、底 z_base から elevation までの直方体を立てる。色は高さ（color_mode = "change" なら elevation − elevation_initial）。
CUBE_LIST は 1 つのマーカーの中で大きさが同じなので、棒の高さを bin_size [m] ごとの組に分け、組ごとに 1 つの CUBE_LIST にする
（棒の高さは組の中央の値に丸まる。既定の 5 mm では見た目に分からない）。
z_base は最初の格子の elevation_initial の最小値 − base_depth（固定）。z_scale で底からの高さを強調できる（既定 1）。
"""
import math

import numpy as np
import rclpy
from geometry_msgs.msg import Point
from grid_map_msgs.msg import GridMap
from rclpy.node import Node
from std_msgs.msg import ColorRGBA
from visualization_msgs.msg import Marker, MarkerArray

# viridis の代表色（0〜1）
_VIRIDIS = np.array([[0.267, 0.005, 0.329], [0.283, 0.141, 0.458], [0.254, 0.265, 0.530], [0.207, 0.372, 0.553],
                     [0.164, 0.471, 0.558], [0.128, 0.567, 0.551], [0.135, 0.659, 0.518], [0.267, 0.749, 0.441],
                     [0.478, 0.821, 0.318], [0.741, 0.873, 0.150], [0.993, 0.906, 0.144]])
# 削った所（負）が青、盛った所（正）が赤の発散する色
_DIVERGING = np.array([[0.020, 0.188, 0.380], [0.263, 0.576, 0.765], [0.969, 0.969, 0.969],
                       [0.839, 0.376, 0.302], [0.404, 0.000, 0.122]])


def _cmap(v, table):
    v = np.clip(np.nan_to_num(v, nan=0.0), 0.0, 1.0) * (len(table) - 1)
    i = np.minimum(np.floor(v).astype(int), len(table) - 2)
    f = (v - i)[:, None]
    return table[i] * (1 - f) + table[i + 1] * f


def grid_layer(arr, rows, cols, outer, inner):
    """grid_map の層を (rows, cols) にする（行は x が減る向き、列は y が減る向き。bull_ope の SimInterface と同じ）"""
    data = np.asarray(arr.data, dtype=np.float32)[arr.layout.data_offset:arr.layout.data_offset + rows * cols]
    m = data.reshape(rows, cols) if (arr.layout.dim and arr.layout.dim[0].label == "row_index") else data.reshape(cols, rows).T
    if outer or inner:
        m = np.roll(m, (-int(outer), -int(inner)), axis=(0, 1))
    return m


class TerrainMarkers(Node):
    def __init__(self):
        super().__init__("bull_ope_viz_terrain_markers")
        self.declare_parameter("grid_topic", "/d37pxi_24/soil_state")
        self.declare_parameter("marker_topic", "/bull_ope_viz/terrain_bars")
        self.declare_parameter("rate", 2.0)            # 棒を作り直す最大の頻度 [Hz]
        self.declare_parameter("bin_size", 0.005)      # 棒の高さを丸める幅 [m]
        self.declare_parameter("base_depth", 0.3)      # 底を elevation_initial の最小値からどれだけ下げるか [m]
        self.declare_parameter("z_scale", 1.0)         # 底からの高さの倍率（強調）
        self.declare_parameter("color_mode", "elevation")   # "elevation" か "change"（elevation − elevation_initial）
        self.declare_parameter("color_min", -0.2)      # 色の下端。elevation では elevation_initial の中央値からの差 [m]
        self.declare_parameter("color_max", 0.4)       # 色の上端
        self.declare_parameter("bar_width", 0.9)       # 棒の幅（マスの大きさに対する比）
        g = lambda n: self.get_parameter(n).value
        self.period = 1.0 / max(g("rate"), 1e-3)
        self.pub = self.create_publisher(MarkerArray, g("marker_topic"), 1)
        self.create_subscription(GridMap, g("grid_topic"), self._on_grid, 1)
        self.last = -math.inf
        self.z_base = None
        self.h_ref = None

    def _on_grid(self, msg):
        t = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        if t >= self.last and t - self.last < self.period:
            return
        self.last = t
        g = lambda n: self.get_parameter(n).value
        info = msg.info
        res = info.resolution
        rows, cols = int(round(info.length_x / res)), int(round(info.length_y / res))
        layers = {n: grid_layer(a, rows, cols, msg.outer_start_index, msg.inner_start_index)
                  for n, a in zip(msg.layers, msg.data)}
        elev = layers.get("elevation")
        if elev is None:
            return
        init = layers.get("elevation_initial", elev)
        if self.z_base is None and np.isfinite(init).any():
            self.z_base = float(np.nanmin(init)) - g("base_depth")
            self.h_ref = float(np.nanmedian(init))
        if self.z_base is None:
            return

        cx, cy = info.pose.position.x, info.pose.position.y
        xs = cx + 0.5 * (rows - 1) * res - res * np.arange(rows)
        ys = cy + 0.5 * (cols - 1) * res - res * np.arange(cols)
        X, Y = np.meshgrid(xs, ys, indexing="ij")
        ok = np.isfinite(elev).ravel()
        x, y, z = X.ravel()[ok], Y.ravel()[ok], elev.ravel()[ok].astype(float)
        if g("color_mode") == "change":
            v = z - init.ravel()[ok]
            lo, hi = g("color_min"), g("color_max")
            m = max(abs(lo), abs(hi))
            rgb = _cmap((v + m) / (2 * m), _DIVERGING)
        else:
            rgb = _cmap((z - self.h_ref - g("color_min")) / (g("color_max") - g("color_min")), _VIRIDIS)

        zs, b = g("z_scale"), g("bin_size")
        h = np.maximum(z - self.z_base, b) * zs          # 底からの棒の高さ（強調後）
        k = np.round(h / b).astype(int)
        w = res * g("bar_width")
        arr = MarkerArray()
        clear = Marker()
        clear.action = Marker.DELETEALL
        arr.markers.append(clear)
        for kk in np.unique(k):
            sel = k == kk
            hb = max(kk * b, b)
            mk = Marker()
            mk.header.frame_id = msg.header.frame_id or "world"
            mk.header.stamp = msg.header.stamp
            mk.ns = "terrain_bars"
            mk.id = int(kk)
            mk.type = Marker.CUBE_LIST
            mk.action = Marker.ADD
            mk.pose.orientation.w = 1.0
            mk.scale.x = mk.scale.y = w
            mk.scale.z = hb
            zc = self.z_base + 0.5 * hb
            mk.points = [Point(x=float(a), y=float(c), z=zc) for a, c in zip(x[sel], y[sel])]
            mk.colors = [ColorRGBA(r=float(r), g=float(gg), b=float(bb), a=1.0) for r, gg, bb in rgb[sel]]
            arr.markers.append(mk)
        self.pub.publish(arr)


def main():
    rclpy.init()
    node = TerrainMarkers()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
