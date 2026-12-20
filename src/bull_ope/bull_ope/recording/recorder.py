"""
blade_state・earthmoving_truth が同じ sim_time でそろうたびに、その時点の全データを CSV に1行書き出す
（2 つの突き合わせは SimInterface が行い、合わせた辞書を渡す。T83b5。相手は T83b8 で debug/soil_truth から替えた）

各トピックはすべて同じシミュレーションから来るので、blade_state・earthmoving_truth(50 Hz)を基準とし、
他のトピックはその時点の最新値を使う（ゼロ次ホールド）。row_sources の関数が返す値（terrain_truth の格子から
作った地形 3 成分など）も、その時点の最新値を足す。

stop() は、エピソードの要約（episodes.jsonl に入る）として、AGX の版（agx_version・agxunity_version。Unity の
episode_status から）を返す。締固めの集計（state_cut_compaction_mean の running 中の集計）は T83b8 で外した
（締固めは compaction_truth に一任する。decisions/2026-12-20_debug_soil_truthをT83cの前に消しh0をterrain_truthから求める.md の 4）。
"""
import csv
import math
import threading

from .. import config as C


class Recorder:
    def __init__(self, iface):
        self.iface = iface
        self.lock = threading.Lock()
        self.active = False
        self.phase = ""
        self.target_depth = float("nan")   # runner が設定する、制限後の目標深さ [m]（排土板を上げるときは −RAISE_HEIGHT）
        self.depth_clipped = False         # 目標深さを制限したか
        self.row_sources = []                # 行ごとに足す値を返す関数（例：格子から作った地形 3 成分。T83b8）
        iface.blade_listeners.append(self._on_blade)

    def start(self, path, ground_h0, origin_xy, labels, meta, constants=None):
        with self.lock:
            self.path = path
            self.file = open(path, "w", newline="")
            self.writer = None
            self.ground_h0 = ground_h0
            self.x0, self.y0 = origin_xy
            self.labels = labels
            self.meta = meta
            self.constants = dict(constants or {})   # エピソードの間変わらない列（h0_grid_n・h0_grid_wait。T83b8）
            self.t0 = None
            self.prev_t = None
            self.cut_volume = 0.0
            self.rows = 0
            if hasattr(self.iface, "reset_pair_dropped"):
                self.iface.reset_pair_dropped()
            self.active = True

    def stop(self):
        with self.lock:
            if not self.active:
                return {"rows": 0, **self.iface.agx_versions()}
            self.active = False
            self.file.close()
            # blade_state・earthmoving_truth の片方しか届かずに捨てた sim_time の数（T83b5）
            dropped = getattr(self.iface, "pair_dropped", 0)
            if hasattr(self.iface, "get_logger"):
                log = self.iface.get_logger()
                if dropped:
                    log.warn(f"記録の間に、blade_state・earthmoving_truth の片方しか届かなかった sim_time を {dropped} 個捨てました")
                else:
                    log.info("blade_state・earthmoving_truth の突き合わせ：捨てた sim_time 0 個")
            # AGX の版（T82）も要約に入れる（episodes.jsonl に agx_version・agxunity_version の列ができる）
            return {"rows": self.rows, "path": self.path, **self.iface.agx_versions()}

    def _on_blade(self, blade):
        if not self.active:
            return
        with self.lock:
            if not self.active:
                return
            joints = self.iface.joints or {}
            pose = self.iface.pose or {}
            imu = getattr(self.iface, "imu", None) or {}
            main_p = getattr(self.iface, "main_pressure", None) or {}
            sim_time = blade.get("sim_time", float("nan"))
            if self.t0 is None:
                self.t0 = sim_time
            dt = 0.0 if self.prev_t is None else max(0.0, sim_time - self.prev_t)
            self.prev_t = sim_time

            # ----- 派生量 -----
            edge_z = blade.get("edge_z", float("nan"))
            depth = self.ground_h0 - edge_z
            speed = math.hypot(pose.get("vx", 0.0), pose.get("vy", 0.0))   # 速さ（向きなし）
            v_forward = pose.get("v_forward", 0.0)                         # 前進で正、後退で負
            distance = math.hypot(pose.get("x", self.x0) - self.x0, pose.get("y", self.y0) - self.y0)
            width = blade.get("blade_width", float("nan"))
            if self.phase == "running" and depth > 0 and math.isfinite(width):
                # 前進しているときだけ積算する（後退中の切削を数えない）
                self.cut_volume += width * depth * max(v_forward, 0.0) * dt
            slip = float("nan")
            if C.SPROCKET_RADIUS:
                w = [abs(joints.get(f"{j}_vel", 0.0)) for j in C.TRACK_JOINTS]
                v_track = sum(w) / len(w) * C.SPROCKET_RADIUS
                if v_track > 1e-3:
                    slip = 1.0 - speed / v_track

            row = {}
            row.update(self.meta)
            row["phase"] = self.phase
            row["target_depth"] = self.target_depth
            row["depth_clipped"] = int(self.depth_clipped)
            row["t"] = sim_time - self.t0
            row.update(blade)
            row.update(joints)
            row.update(pose)
            # 車体の IMU の加速度（届いていなければ NaN。列は常に書く）
            row.update({k: imu.get(k, float("nan")) for k in ("imu_ax", "imu_ay", "imu_az")})
            # シリンダのメイン圧（届いていなければ NaN。列は常に書く）
            row.update({k: main_p.get(k, float("nan")) for k in C.MAIN_PRESSURE_NAMES})
            row.update(cmd_vx=self.iface.cmd_vx, cmd_wz=self.iface.cmd_wz, cmd_lift=self.iface.cmd_lift)
            row.update(ground_h0=self.ground_h0, depth=depth, speed=speed, distance=distance,
                       cut_volume=self.cut_volume, slip_ratio=slip)
            # T83b8：h0 を求めたときの格子の数・待った時間と、terrain_truth の格子から作った地形 3 成分
            row.update(self.constants)
            for src in self.row_sources:
                row.update(src())
            row.update(self.labels)

            if self.writer is None:
                self.writer = csv.DictWriter(self.file, fieldnames=list(row.keys()),
                                             extrasaction="ignore", restval="")
                self.writer.writeheader()
            self.writer.writerow(row)
            self.rows += 1