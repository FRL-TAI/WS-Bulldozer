"""
【T66：PINN の学習データ】確定した推定の作業（地山の切削、深さ 12 cm、0.5 m/s、L = 8.125 m）で、
(c, φ) を想定範囲の全体から Sobol 列で取った点を1本ずつ回すエピソード

動きは ex_design（T60〜T65）と同じ：lowering で目標深さまで下ろし、0.5 m/s で一定に進む。
記録は L = 8.125 m より少し先（MAX_DISTANCE = 8.5 m）まで取る。
土質は「下限 = 上限」で固定する。ρ 1,474 kg/m³・s 1.28・K = 1（dirt_1、締固めの加工なし）は固定。
高さのグリッドは記録する。締固めは記録しない。

点：scipy の Sobol 列（2次元、scramble あり、seed = SOBOL_SEED）で 2^9 = 512 点を作り、最初の N_POINTS = 300 点を使う。
  c = 0〜30 kPa、φ = 25〜50°。
エピソード名：
  ex_pinn_t66_p000 〜 ex_pinn_t66_p299   本番（Sobol の点の順）
  ex_pinn_t66_corner_hard（c 30 kPa・φ 50°）・ex_pinn_t66_corner_soft（c 0・φ 25°）   確かめ用の範囲の角
学習・検証・テストの分け方は split_t66()（エピソード単位の乱数、seed = SPLIT_SEED、240・30・30）。
点の一覧は analysis/pinn/make_points.py が data/pinn/t66/points.csv に書く。

決定：notes の decisions/2026-12-13_PINNの学習データの設計.md
"""
import numpy as np

from ..episode import Command, Episode
from .ex_ident_flat_cut import BASE_SOIL

DEPTH = 0.12
SPEED = 0.5
L_TASK = 8.125
MAX_DISTANCE = 8.5
C_RANGE = (0.0, 30000.0)        # Pa
PHI_RANGE = (25.0, 50.0)        # deg
N_POINTS = 300
SOBOL_M = 9                     # 2^9 = 512 点を作って先頭から使う
SOBOL_SEED = 66
SPLIT_SEED = 6601
SPLIT_SIZES = {"train": 240, "val": 30, "test": 30}
CORNERS = {
    "corner_hard": (30000.0, 50.0),
    "corner_soft": (0.0, 25.0),
}


def t66_points():
    """[(名前, c [Pa], φ [deg])]（本番の 300 点、Sobol の順）"""
    from scipy.stats import qmc
    u = qmc.Sobol(d=2, scramble=True, seed=SOBOL_SEED).random_base2(m=SOBOL_M)[:N_POINTS]
    c = C_RANGE[0] + (C_RANGE[1] - C_RANGE[0]) * u[:, 0]
    phi = PHI_RANGE[0] + (PHI_RANGE[1] - PHI_RANGE[0]) * u[:, 1]
    return [(f"p{i:03d}", round(float(c[i]), 1), round(float(phi[i]), 3)) for i in range(N_POINTS)]


def split_t66():
    """点の番号 → "train" / "val" / "test"（エピソード単位の乱数）"""
    perm = np.random.default_rng(SPLIT_SEED).permutation(N_POINTS)
    out, k = {}, 0
    for name, n in SPLIT_SIZES.items():
        for i in perm[k:k + n]:
            out[int(i)] = name
        k += n
    return out


class _Pinn(Episode):
    """共通部分（name がないので一覧には出ない）"""
    RECORD_HEIGHT_GRID = True
    MAX_DISTANCE = MAX_DISTANCE
    TIMEOUT = 60.0
    POINT = ""

    def sample_params(self, rng):
        return {"depth": DEPTH, "speed": SPEED, "max_distance": MAX_DISTANCE, "point": self.POINT}

    def operation(self, obs):
        return Command(speed=SPEED, depth=DEPTH)


def _make(key, c, phi):
    soil = dict(BASE_SOIL)
    soil.update(cohesion=float(c), friction_angle_deg=float(phi))
    attrs = {
        "__module__": __name__,
        "__doc__": f"PINN の学習データ {key}：c={c:g} Pa、φ={phi:g}°",
        "name": f"ex_pinn_t66_{key}",
        "description": f"【T66】深さ 12 cm で {MAX_DISTANCE:g} m 削る（c={c / 1e3:.2f} kPa、φ={phi:.2f}°）",
        "SOIL_RANGES": {k: (v, v) for k, v in soil.items()},   # 下限 = 上限 で固定
        "POINT": key,
    }
    return type(f"Pinn_t66_{key}", (_Pinn,), attrs)


for _key, _c, _phi in t66_points():
    _cls = _make(_key, _c, _phi)
    globals()[_cls.__name__] = _cls
for _key, (_c, _phi) in CORNERS.items():
    _cls = _make(_key, _c, _phi)
    globals()[_cls.__name__] = _cls
