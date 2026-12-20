"""
Unity の TerrainFieldPublisher が /d37pxi_24/soil_state に送る地形の高さの格子（grid_map_msgs/GridMap）を、
エピソードごとに <名前>_terrain.npz へ保存する（T83b6。notes decisions/2026-12-20_soil_stateを地形の場の真値の格子にする.md）

記録の範囲：Recorder（ep*.csv）と同じく、記録の開始（lowering の前）から終了（raising の後）まで。
間引き：TERRAIN_RECORD_PERIOD 秒（シミュレーション時刻）おき。0 なら届いたものをすべて。

npz の中身：
  sim_time          (N,)            格子の stamp [s]（物理の時刻。ep*.csv の sim_time と同じ時計）
  phase             (N,)            受信したときの記録の phase（文字列）
  elevation         (N, rows, cols) 粒子を含む見える表面の高さ [m]（float32）
  elevation_initial (rows, cols)    最初の格子の elevation_initial（setup の地形の加工の後の高さ）[m]（float32）
  initial_changed   ()              記録の間に elevation_initial が最初の格子と変わった格子の数（ふつう 0）
  x (rows,)・y (cols,)              マスの中心の座標 [m]（frame_id。行は x が減る向き、列は y が減る向き）
  frame_id・resolution・length_x・length_y・center_x・center_y・rows・cols・record_period
"""
import threading

import numpy as np

from .. import config as C


class TerrainRecorder:
    KEY = "terrain"   # episodes.jsonl の要約の列名の頭（terrain_path など）

    def __init__(self, iface):
        self.iface = iface
        self.lock = threading.Lock()
        self.active = False
        # 地形の格子を受けない iface（疑似の機体など）では、何も記録しない
        listeners = getattr(iface, "terrain_listeners", None)
        if listeners is not None:
            listeners.append(self._on_terrain)

    def start(self, path, period=None, phase_fn=None):
        with self.lock:
            self.path = path
            self.period = C.TERRAIN_RECORD_PERIOD if period is None else float(period)
            self.phase_fn = phase_fn
            self.times, self.phases, self.frames = [], [], []
            self.info = None
            self.initial = None
            self.initial_changed = 0
            self.last = -np.inf
            self.active = True

    def _on_terrain(self, d):
        if not self.active:
            return
        with self.lock:
            if not self.active:
                return
            t = d["stamp"]
            if self.period > 0 and t - self.last < self.period - 1e-6:
                return
            elev = d["layers"].get("elevation")
            init = d["layers"].get("elevation_initial")
            if elev is None:
                return
            if self.info is None:
                self.info = {k: d[k] for k in ("frame_id", "resolution", "length_x", "length_y",
                                               "center_x", "center_y", "rows", "cols", "x", "y")}
                self.initial = None if init is None else init.copy()
            elif elev.shape != self.frames[0].shape:
                return   # 格子の形が途中で変わったものは記録しない（ふつう起きない）
            if init is not None and self.initial is not None and not np.array_equal(init, self.initial, equal_nan=True):
                self.initial_changed += 1
            self.times.append(t)
            self.phases.append(self.phase_fn() if self.phase_fn else "")
            self.frames.append(elev.astype(np.float32, copy=True))
            self.last = t

    def stop(self):
        """記録を閉じて npz を書く。要約（episodes.jsonl に入る）を返す"""
        with self.lock:
            if not self.active:
                return {}
            self.active = False
            n = len(self.frames)
            if n == 0:
                print(f"注意: 地形の格子（soil_state）が 1 つも届きませんでした（{self.path} は書きません）")
                return {f"{self.KEY}_path": None, f"{self.KEY}_frames": 0}
            info = self.info
            initial = self.initial if self.initial is not None else np.full_like(self.frames[0], np.nan)
            np.savez_compressed(
                self.path,
                sim_time=np.asarray(self.times, dtype=np.float64),
                phase=np.asarray(self.phases),
                elevation=np.stack(self.frames),
                elevation_initial=initial.astype(np.float32),
                initial_changed=np.int64(self.initial_changed),
                x=np.asarray(info["x"]), y=np.asarray(info["y"]),
                frame_id=np.asarray(info["frame_id"]),
                resolution=np.float64(info["resolution"]),
                length_x=np.float64(info["length_x"]), length_y=np.float64(info["length_y"]),
                center_x=np.float64(info["center_x"]), center_y=np.float64(info["center_y"]),
                rows=np.int64(info["rows"]), cols=np.int64(info["cols"]),
                record_period=np.float64(self.period))
            if self.initial_changed:
                print(f"注意: 記録の間に elevation_initial が {self.initial_changed} 回変わりました（{self.path}）")
            return {f"{self.KEY}_path": self.path, f"{self.KEY}_frames": n,
                    f"{self.KEY}_initial_changed": self.initial_changed}
