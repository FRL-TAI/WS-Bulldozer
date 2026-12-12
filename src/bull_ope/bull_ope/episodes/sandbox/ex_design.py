"""
【T60：推定の作業の候補】平らな地山を深さ一定（6・9・12 cm）で、使える最大の距離（16 m）まで削るエピソード

動きは phase1 の flat_cut（ex_ident_flat_cut）と同じ：lowering で目標深さまで下ろし、0.5 m/s で一定に進む。
土質は「下限 = 上限」で固定する。点は ex_ident_flat_cut の POINTS の base・phi_m10・phi_p10・c_m1p5・c_p1p5、
それに実行できるかの確認に使う範囲の端の2つの土（hard・soft）。高さのグリッド（T57）を記録する。
締固めの記録は取らない（推定の対象は c・φ）。

距離 L_MAX = 16 m の理由（T60 の手順0）：地形は 80 m × 80 m で、刃先の前に約 50 m あるが、
  - bull_ope の SAFE_RADIUS（開始位置から 20 m で止める）を超えない（4 m の余裕）、
  - 地形の経路の観測 vis_net_*（刃先の後ろ 16 m〜前 3 m の窓）に削り始めが入る、
  - 高さのグリッドの範囲（刃先の開始位置から x −1〜17 m）に刃先が入る、
の3つで 16 m にした。解析では、この記録を距離 L で打ち切って「L で終わる作業」として比べる。

エピソード名は ex_design_d<深さ cm>_<点>（例：ex_design_d9_base、ex_design_d12_hard）。
決定：notes の decisions/2026-12-13_推定の作業の設計の基準.md
"""
from ..episode import Command, Episode
from .ex_ident_flat_cut import BASE_SOIL, POINTS

L_MAX = 16.0
DESIGN_DEPTHS = {"d6": 0.06, "d9": 0.09, "d12": 0.12}
DESIGN_POINTS = ("base", "phi_m10", "phi_p10", "c_m1p5", "c_p1p5")
# 範囲の端の土（実行できるかの確認だけに使う。s は基準のまま）
EDGE_SOILS = {
    "hard": {"cohesion": 30000.0, "friction_angle_deg": 49.98, "density": 1900.0},
    "soft": {"cohesion": 0.0, "friction_angle_deg": 25.0, "density": 1200.0},
}


class _Design(Episode):
    """共通部分（name がないので一覧には出ない）"""
    RECORD_HEIGHT_GRID = True
    DEPTH = 0.09
    SPEED = 0.5
    MAX_DISTANCE = L_MAX
    TIMEOUT = 100.0
    POINT = "base"

    def sample_params(self, rng):
        return {"depth": self.DEPTH, "speed": self.SPEED, "max_distance": self.MAX_DISTANCE, "point": self.POINT}

    def operation(self, obs):
        return Command(speed=self.SPEED, depth=self.DEPTH)


def _make(dkey, depth, key, change):
    soil = dict(BASE_SOIL)
    soil.update(change)
    desc = "、".join(f"{k}={v:g}" for k, v in change.items()) or "基準（dirt_1）"
    attrs = {
        "__module__": __name__,
        "__doc__": f"推定の作業の候補 {dkey}：{desc}",
        "name": f"ex_design_{dkey}_{key}",
        "description": f"【T60】深さ {depth * 100:g} cm で {L_MAX:g} m 削る（{desc}）",
        "SOIL_RANGES": {k: (v, v) for k, v in soil.items()},   # 下限 = 上限 で固定
        "DEPTH": depth,
        "POINT": key,
    }
    return type(f"Design_{dkey}_{key}", (_Design,), attrs)


for _dkey, _depth in DESIGN_DEPTHS.items():
    for _key in DESIGN_POINTS:
        _cls = _make(_dkey, _depth, _key, POINTS[_key])
        globals()[_cls.__name__] = _cls
    for _key, _change in EDGE_SOILS.items():
        _cls = _make(_dkey, _depth, _key, _change)
        globals()[_cls.__name__] = _cls
