"""
【T56：ふるい分けの実験】c と ρ を分ける案（案1 速度・案2 止まる・下がる・案3 刃の高さ）を入れた試し押し（要 AGX_GRID_CONTROL）

盛土：phase1 の pile_push と同じ（開始時の刃先から 3 m、長さ 2 m・高さ 0.3 m・幅 3.0 m。loose_layer_rect）。
土質：基準（dirt_1、s 1.28。maxDensity は Unity の案D）から1つだけずらす。点は ex_ident_flat_cut の POINTS の
base・c_m1p5・c_p1p5・rho_m70・rho_p70（phase1 の刻みと同じ）。φ は動かさない。
刃先の目標：開始時の地面の高さ ground_h0 から +0.02 m（目標深さ −0.02 m）。以下「地面の高さ」はこの高さ。
締固めの記録（phase1 の pile_push と同じ）と、高さのグリッド（T57）を記録する。

案（obs.distance は開始位置からの機体の進み。刃先の進みと同じ。盛土の前端は 3.0 m、後端は 5.0 m）：
  s0 基準      ：0.5 m/s で一定、14 m 進む。
  s1 速度      ：盛土の前端から 1 m（4.0 m）までは 0.5 m/s、そのあと 2 m（〜6.0 m）を 0.8 m/s、残りを 0.3 m/s。14 m 進む。
  s2 止まる・下がる：0.5 m/s で盛土の後端を 1 m 越える（6.0 m）まで押し、5 秒止まり、0.1 m/s で 0.2 m 下がり、
                 3 秒止まって終わる。is_done() は状態で判定する（ex_shuttle と同じ書き方）。刃の高さは変えない。
  s3 刃の高さ  ：盛土の前端から 1 m（4.0 m）までは地面の高さ、そこから盛土の後端（5.0 m）までは地面から +0.15 m、
                 そのあとは地面の高さ。0.5 m/s で 14 m 進む。
エピソード名は ex_screen_<案>_<点>（例：ex_screen_s2_rho_p70）。

【T58】刃の深さを変えた試し押し：s0 と同じ（0.5 m/s で一定、14 m）で、目標深さだけを 0.00・0.02・0.05 m
（正が地面より下）にする。エピソード名は ex_screen_d<深さ cm>_<点>（ex_screen_d0_*・d2_*・d5_*）。
決定：notes の decisions/2026-12-13_盛土と地山の土質を同一としブレードを地面より下げてよいとする.md
決定：notes の decisions/2026-12-12_cとρを分ける案をふるい分けの実験で選ぶ.md、
      decisions/2026-12-12_T55の結果とT56の設計の見直し.md、decisions/2026-12-12_T57の未解決の扱いと刃の前の体積の扱い.md
"""
from ..episode import Command
from .ex_ident_flat_cut import BASE_SOIL, POINTS
from .ex_ident_pile_push import PILE_LENGTH, PILE_START, _IdentPilePush

SCREEN_POINTS = ("base", "c_m1p5", "c_p1p5", "rho_m70", "rho_p70")

DEPTH_GROUND = -0.02          # 地面の高さ（ground_h0 + 0.02 m）
PILE_FRONT = PILE_START                   # 3.0 m
PILE_REAR = PILE_START + PILE_LENGTH      # 5.0 m


class _Screen(_IdentPilePush):
    """共通部分（name がないので一覧には出ない）"""
    RECORD_HEIGHT_GRID = True
    DEPTH = DEPTH_GROUND
    SPEED = 0.5
    MAX_DISTANCE = 14.0
    TIMEOUT = 80.0
    PLAN = "s0"

    def sample_params(self, rng):
        p = super().sample_params(rng)
        p["plan"] = self.PLAN
        return p

    def operation(self, obs):
        return Command(speed=self.SPEED, depth=self.DEPTH)


class _ScreenS1(_Screen):
    """案1：速度を変える"""
    PLAN = "s1"
    V_HIT, V_FAST, V_SLOW = 0.5, 0.8, 0.3
    X_FAST, X_SLOW = PILE_FRONT + 1.0, PILE_FRONT + 3.0   # 4.0 m、6.0 m

    def speed_at(self, d):
        if d < self.X_FAST:
            return self.V_HIT
        if d < self.X_SLOW:
            return self.V_FAST
        return self.V_SLOW

    def operation(self, obs):
        return Command(speed=self.speed_at(obs.distance), depth=self.DEPTH)


class _ScreenS2(_Screen):
    """案2：止まる・少し下がる（状態で動く）"""
    PLAN = "s2"
    X_STOP = PILE_REAR + 1.0     # 6.0 m
    STOP1, BACK_DIST, BACK_SPEED, STOP2 = 5.0, 0.2, 0.1, 3.0
    TIMEOUT = 60.0

    def __init__(self, seed, soil=None):
        super().__init__(seed, soil)
        self.state = "push"      # push → stop1 → back → stop2 → done
        self.t_state = 0.0       # その状態に入った時刻
        self.d_back0 = None      # 下がり始めた位置

    def _go(self, state, t):
        self.state, self.t_state = state, t

    def _update(self, obs):
        if self.state == "push" and obs.distance >= self.X_STOP:
            self._go("stop1", obs.t)
        elif self.state == "stop1" and obs.t - self.t_state >= self.STOP1:
            self._go("back", obs.t)
            self.d_back0 = obs.distance
        elif self.state == "back" and obs.distance <= self.d_back0 - self.BACK_DIST:
            self._go("stop2", obs.t)
        elif self.state == "stop2" and obs.t - self.t_state >= self.STOP2:
            self._go("done", obs.t)

    def operation(self, obs):
        self._update(obs)
        if self.state == "push":
            return Command(speed=self.SPEED, depth=self.DEPTH)
        if self.state == "back":
            return Command(speed=-self.BACK_SPEED, depth=self.DEPTH)
        return Command(speed=0.0, depth=self.DEPTH)

    def is_done(self, obs):
        self._update(obs)
        return self.state == "done" or obs.t >= self.TIMEOUT


class _ScreenS3(_Screen):
    """案3：盛土の中ほどで刃を上げる"""
    PLAN = "s3"
    RAISE = 0.15
    X_UP, X_DOWN = PILE_FRONT + 1.0, PILE_REAR   # 4.0 m、5.0 m

    def depth_at(self, d):
        return self.DEPTH - self.RAISE if self.X_UP <= d < self.X_DOWN else self.DEPTH

    def operation(self, obs):
        return Command(speed=self.SPEED, depth=self.depth_at(obs.distance))


_DESC = {
    "s0": "基準：0.5 m/s で一定",
    "s1": "速度：前端 +1 m まで 0.5、次の 2 m を 0.8、残りを 0.3 m/s",
    "s2": "止まる・下がる：後端 +1 m で 5 秒止まり、0.2 m 下がって 3 秒止まる",
    "s3": "刃の高さ：前端 +1 m〜後端は地面 +0.15 m",
}


def _make(base, plan, key):
    soil = dict(BASE_SOIL)
    soil.update(POINTS[key])
    attrs = {
        "__module__": __name__,
        "__doc__": f"ふるい分けの実験 {plan}：{key}",
        "name": f"ex_screen_{plan}_{key}",
        "description": f"【T56】3 m 先の盛土（2 m × 0.3 m）を地面 +2 cm で押す。{_DESC[plan]}（{key}）",
        "SOIL_RANGES": {k: (v, v) for k, v in soil.items()},   # 下限 = 上限 で固定
        "POINT": key,
    }
    return type(f"Screen_{plan}_{key}", (base,), attrs)


# T58：深さ違い（s0 と同じ動き）
T58_DEPTHS = {"d0": 0.00, "d2": 0.02, "d5": 0.05}
for _plan, _depth in T58_DEPTHS.items():
    _DESC[_plan] = f"基準の動きで目標深さ {_depth:.2f} m（地面より下）"
    _base = type(f"_Screen_{_plan}", (_Screen,), {"__module__": __name__, "DEPTH": _depth, "PLAN": _plan})
    for _key in SCREEN_POINTS:
        _cls = _make(_base, _plan, _key)
        _cls.description = f"【T58】3 m 先の盛土（2 m × 0.3 m）を目標深さ {_depth:.2f} m で押す。0.5 m/s で一定（{_key}）"
        globals()[_cls.__name__] = _cls

for _plan, _base in (("s0", _Screen), ("s1", _ScreenS1), ("s2", _ScreenS2), ("s3", _ScreenS3)):
    for _key in SCREEN_POINTS:
        _cls = _make(_base, _plan, _key)
        globals()[_cls.__name__] = _cls
