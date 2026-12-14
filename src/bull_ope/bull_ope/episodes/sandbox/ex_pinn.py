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

【T78：新しい範囲】範囲を c 0〜10 kPa・φ 25〜45° に改めた点の組 t78 を足す（作り方は T66 と同じ、Sobol の seed 78・分け方の seed 7801）。
エピソード名は ex_pinn_t78_p000 〜 ex_pinn_t78_p299。T66 の組（t66）の値と名前は変えない。
点と分け方は points(set)・split(set)。t66_points()・split_t66() は t66 の組を返す（前と同じ）。
決定：notes の decisions/2026-12-15_cとφの想定範囲をc0〜10kPa・φ25〜45°に改める.md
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
# 点の組 → c の範囲 [Pa]、φ の範囲 [deg]、Sobol の seed、分け方の seed
SETS = {
    "t66": dict(c=C_RANGE, phi=PHI_RANGE, sobol_seed=SOBOL_SEED, split_seed=SPLIT_SEED),
    "t78": dict(c=(0.0, 10000.0), phi=(25.0, 45.0), sobol_seed=78, split_seed=7801),
}
CORNERS = {
    "corner_hard": (30000.0, 50.0),
    "corner_soft": (0.0, 25.0),
}


def points(set_name="t66"):
    """[(名前, c [Pa], φ [deg])]（本番の 300 点、Sobol の順）"""
    from scipy.stats import qmc
    S = SETS[set_name]
    u = qmc.Sobol(d=2, scramble=True, seed=S["sobol_seed"]).random_base2(m=SOBOL_M)[:N_POINTS]
    c = S["c"][0] + (S["c"][1] - S["c"][0]) * u[:, 0]
    phi = S["phi"][0] + (S["phi"][1] - S["phi"][0]) * u[:, 1]
    return [(f"p{i:03d}", round(float(c[i]), 1), round(float(phi[i]), 3)) for i in range(N_POINTS)]


def t66_points():
    return points("t66")


def split(set_name="t66"):
    """点の番号 → "train" / "val" / "test"（エピソード単位の乱数）"""
    perm = np.random.default_rng(SETS[set_name]["split_seed"]).permutation(N_POINTS)
    out, k = {}, 0
    for name, n in SPLIT_SIZES.items():
        for i in perm[k:k + n]:
            out[int(i)] = name
        k += n
    return out


def split_t66():
    return split("t66")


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


def _make(key, c, phi, set_name="t66"):
    soil = dict(BASE_SOIL)
    soil.update(cohesion=float(c), friction_angle_deg=float(phi))
    attrs = {
        "__module__": __name__,
        "__doc__": f"PINN の学習データ {key}：c={c:g} Pa、φ={phi:g}°",
        "name": f"ex_pinn_{set_name}_{key}",
        "description": f"【{set_name.upper()}】深さ 12 cm で {MAX_DISTANCE:g} m 削る（c={c / 1e3:.2f} kPa、φ={phi:.2f}°）",
        "SOIL_RANGES": {k: (v, v) for k, v in soil.items()},   # 下限 = 上限 で固定
        "POINT": key,
    }
    return type(f"Pinn_{set_name}_{key}", (_Pinn,), attrs)


for _key, _c, _phi in t66_points():
    _cls = _make(_key, _c, _phi)
    globals()[_cls.__name__] = _cls
for _key, (_c, _phi) in CORNERS.items():
    _cls = _make(_key, _c, _phi)
    globals()[_cls.__name__] = _cls
for _key, _c, _phi in points("t78"):
    _cls = _make(_key, _c, _phi, "t78")
    globals()[_cls.__name__] = _cls
