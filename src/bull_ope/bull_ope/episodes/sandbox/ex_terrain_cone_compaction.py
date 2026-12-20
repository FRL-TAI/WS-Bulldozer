"""【地形：確かめ】締固めの指定と円錐の山 2 つを 1 つの setup で組み合わせ、止まって見てから押す（T83b10 段3・段4）。

terrain_ops（並んだ順に加工する。「締固め → 土を積む」の順）:
  1. compaction_rect：前方 0〜10 m・左右 ±2.5 m の地表から 0.5 m までを締固めの程度 1.10 にする
  2. loose_cone：中心 (4, 0)・高さ 0.5 m・半径 1.5 m（斜面 約 18°）
  3. loose_cone：中心 (8, 0)・高さ 0.5 m・半径 0.75 m（斜面 約 34°）
操作：排土板を上げたまま 10 s 止まり（積んだ形が崩れないかを見る）、そのあと深さ 2 cm・0.5 m/s で 10 m 進む（山を押す）。
地形の格子（*_terrain.npz）を analysis/terrain/pile_spread.py で読む：
  python3 analysis/terrain/pile_spread.py <記録の CSV> --cone 4 0 0.5 1.5 --cone 8 0 0.5 0.75 --t-max 10
要 AGX_GRID_CONTROL（無効ならスキップされる）。
"""
from ..episode import Command, Episode, TerrainOp
from .ex_ident_flat_cut import BASE_SOIL

COMPACTION = 1.10
CONES = ((4.0, 0.0, 0.5, 1.5), (8.0, 0.0, 0.5, 0.75))   # (x, y, height, radius) [m]


class ExTerrainConeCompaction(Episode):
    name = "ex_terrain_cone_compaction"
    description = "【地形】締固め 1.10 の上に円錐の山 2 つ（半径 1.5・0.75 m、高さ 0.5 m）を積み、10 s 止まってから深さ 2 cm で 10 m 押す"
    REQUIRES_GRID_CONTROL = True
    SOIL_RANGES = {k: (v, v) for k, v in BASE_SOIL.items()}   # dirt_1 に固定
    WAIT = 10.0           # 止まる時間 [s]
    DEPTH = 0.02          # 押すときの刃先の深さ [m]
    SPEED = 0.5           # 押す速さ [m/s]
    MAX_DISTANCE = 10.0   # 押す距離 [m]
    TIMEOUT = 50.0        # 走行時間の上限 [s]（止まる 10 s を含む）

    def sample_params(self, rng):
        return {"compaction": COMPACTION, "cones": [list(c) for c in CONES], "wait": self.WAIT,
                "depth": self.DEPTH, "speed": self.SPEED, "max_distance": self.MAX_DISTANCE}

    def terrain_ops(self):
        ops = [TerrainOp("compaction_rect", 0.0, 10.0, -2.5, 2.5, value=COMPACTION, depth=0.5)]
        ops += [TerrainOp("loose_cone", x=x, y=y, height=h, radius=r) for (x, y, h, r) in CONES]
        return ops

    def operation(self, obs):
        if obs.t < self.WAIT:
            return Command(speed=0.0, depth=None)   # depth=None で排土板を上げたまま止まる
        return Command(speed=self.SPEED, depth=self.DEPTH)
