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

【T62：既知とした量のずれの感度】確定した作業（12 cm）だけに、ρ の点（基準 ±100 kg/m³）と、
地山の元の締固めの程度の点（基準 1 ± 0.03、phase1 の締固めの列と同じ compaction_rect、地表から 0.8 m）を足す。
締固めの範囲は、開始時の履帯の後ろから 16 m 進んだ刃先の先までを覆う（x −5〜18 m）。
Unity 側では maxDensity = 1.357·ρ（案D）になるので、ρ の点でも締固めの上限は変わらない。
決定：notes の decisions/2026-12-13_推定の作業を12cm・8.125mに確定する.md

【T63：s の感度】確定した作業（12 cm）に、膨張率 s の点（基準 1.28 ± 0.06、phase1 の s_m0p06・s_p0p06 と同じ値）を足す。
ρ の点は T62 と同じ名前のまま回し足す（記録は data/design/t63/）。
決定：notes の decisions/2026-12-13_T62の未解決の扱い.md
"""
from ..episode import Command, Episode
from .ex_ident_flat_cut import BASE_SOIL, POINTS, CompactionMixin

L_MAX = 16.0
DESIGN_DEPTHS = {"d6": 0.06, "d9": 0.09, "d12": 0.12}
DESIGN_POINTS = ("base", "phi_m10", "phi_p10", "c_m1p5", "c_p1p5")
# 範囲の端の土（実行できるかの確認だけに使う。s は基準のまま）
EDGE_SOILS = {
    "hard": {"cohesion": 30000.0, "friction_angle_deg": 49.98, "density": 1900.0},
    "soft": {"cohesion": 0.0, "friction_angle_deg": 25.0, "density": 1200.0},
}
# T62：既知とした量の点（深さ 12 cm だけ）
SENS_DEPTHS = ("d12",)
SENS_SOIL_POINTS = {
    "rho_m100": {"density": 1374.0},   # ρ − 100 kg/m³
    "rho_p100": {"density": 1574.0},   # ρ + 100 kg/m³
    "s_m0p06": {"swell_factor": 1.22},  # s − 0.06（T63）
    "s_p0p06": {"swell_factor": 1.34},  # s + 0.06（T63）
}
SENS_COMPACTION_POINTS = {
    "k_m0p03": 0.97,   # 地山の元の締固めの程度 − 0.03
    "k_p0p03": 1.03,   # 地山の元の締固めの程度 + 0.03
}
SENS_COMPACTION_RECT = (-5.0, 18.0, -2.5, 2.5)   # エピソード座標の x_start, x_end, y_min, y_max [m]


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


def _make(dkey, depth, key, change, compaction=None):
    soil = dict(BASE_SOIL)
    soil.update(change)
    desc = "、".join(f"{k}={v:g}" for k, v in change.items()) or "基準（dirt_1）"
    if compaction is not None:
        desc = f"地山の元の締固めの程度 {compaction:g}"
    attrs = {
        "__module__": __name__,
        "__doc__": f"推定の作業の候補 {dkey}：{desc}",
        "name": f"ex_design_{dkey}_{key}",
        "description": f"【{'T60' if key in DESIGN_POINTS or key in EDGE_SOILS else ('T63' if key.startswith('s_') else 'T62')}】深さ {depth * 100:g} cm で {L_MAX:g} m 削る（{desc}）",
        "SOIL_RANGES": {k: (v, v) for k, v in soil.items()},   # 下限 = 上限 で固定
        "DEPTH": depth,
        "POINT": key,
    }
    if compaction is None:
        return type(f"Design_{dkey}_{key}", (_Design,), attrs)
    attrs.update(COMPACTION=float(compaction), COMPACTION_RECT=SENS_COMPACTION_RECT)
    return type(f"Design_{dkey}_{key}", (CompactionMixin, _Design), attrs)


for _dkey, _depth in DESIGN_DEPTHS.items():
    for _key in DESIGN_POINTS:
        _cls = _make(_dkey, _depth, _key, POINTS[_key])
        globals()[_cls.__name__] = _cls
    for _key, _change in EDGE_SOILS.items():
        _cls = _make(_dkey, _depth, _key, _change)
        globals()[_cls.__name__] = _cls

for _dkey in SENS_DEPTHS:
    for _key, _change in SENS_SOIL_POINTS.items():
        _cls = _make(_dkey, DESIGN_DEPTHS[_dkey], _key, _change)
        globals()[_cls.__name__] = _cls
    for _key, _val in SENS_COMPACTION_POINTS.items():
        _cls = _make(_dkey, DESIGN_DEPTHS[_dkey], _key, {}, compaction=_val)
        globals()[_cls.__name__] = _cls
