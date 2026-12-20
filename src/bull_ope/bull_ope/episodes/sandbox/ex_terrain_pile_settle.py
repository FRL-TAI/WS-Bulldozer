"""【地形：確かめ】pile_push と同じ長方形の盛土を積み、排土板を上げたまま 10 s 止まる（T83b10 段1）。

積んだ土が、指定した長方形の外に出ないか（崩れて広がらないか）を、機体の動きと重ならずに見るためのエピソード。
長方形は ex_ident_pile_push と同じ（開始時の刃先から前方 3〜5 m・左右 ±1.5 m、厚さ 0.3 m）。
地形の格子（*_terrain.npz）を analysis/terrain/pile_spread.py で読む：
  python3 analysis/terrain/pile_spread.py <記録の CSV> --rect 3 5 -1.5 1.5 --approach -100
要 AGX_GRID_CONTROL（無効ならスキップされる）。
"""
from ..episode import Command, Episode, TerrainOp
from .ex_ident_flat_cut import BASE_SOIL
from .ex_ident_pile_push import PILE_HEIGHT, PILE_LENGTH, PILE_START, PILE_WIDTH


class ExTerrainPileSettle(Episode):
    name = "ex_terrain_pile_settle"
    description = "【地形】pile_push と同じ盛土（3〜5 m・幅 3 m・0.3 m）を積み、排土板を上げたまま 10 s 止まる"
    REQUIRES_GRID_CONTROL = True
    SOIL_RANGES = {k: (v, v) for k, v in BASE_SOIL.items()}   # dirt_1 に固定
    DURATION = 10.0   # 止まる時間 [s]

    def sample_params(self, rng):
        return {"pile_start": PILE_START, "pile_length": PILE_LENGTH, "pile_width": PILE_WIDTH,
                "pile_height": PILE_HEIGHT, "duration": self.DURATION}

    def terrain_ops(self):
        return [TerrainOp("loose_layer_rect", PILE_START, PILE_START + PILE_LENGTH,
                          -PILE_WIDTH / 2, PILE_WIDTH / 2, value=PILE_HEIGHT)]

    def operation(self, obs):
        return Command(speed=0.0, depth=None)   # depth=None で排土板を上げる

    def is_done(self, obs):
        return obs.t >= self.DURATION
