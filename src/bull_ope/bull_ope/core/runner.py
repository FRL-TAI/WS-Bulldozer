"""
1つのエピソードを実行する共通処理 ( collect_data, test_episode の両方から使う)

流れ：
0. シーンの読み込み直し(機体・地形・AGX の状態をすべて初期状態に戻す)
1. 設定（土質・地形の加工）
2. 地面高さの計測
3. 記録開始（エピソードの CSV と、RECORD_COMPACTION のエピソードでは締固めの CSV、RECORD_HEIGHT_GRID のエピソードでは高さのグリッドの CSV）
4. 排土板を下げる
5. 走行
6. 排土板を上げる
7. 記録終了（締固めの CSV は、phase を done にした後の最後の記録を受け取ってから閉じる）

開始位置への後退は行わない（次のエピソードの最初にシーンを読み込み直すため）。
"""
import math
import numbers
import os

import numpy as np

from .. import config as C
from ..episodes import Command, Observation
from ..estimation import grid_terrain as GT
from ..recording.compaction_recorder import CompactionRecorder, HeightGridRecorder
from ..recording.terrain_recorder import TerrainRecorder
from ..recording.recorder import Recorder


class SkipEpisode(Exception):
    """実行条件を満たさないため飛ばすエピソード"""


class InvalidCommand(RuntimeError):
    """エピソードが不正な指令（Command 以外、NaN・無限大など）を返した"""


class SafetyStop(RuntimeError):
    """機体が危険な状態になった（開始位置から離れすぎ・大きく傾いた・深く入り込みすぎた）ため止めた"""


class EpisodeRunner:
    def __init__(self, iface):
        self.iface = iface
        self.recorder = Recorder(iface)
        self.compaction = CompactionRecorder(iface)
        self.heightgrid = HeightGridRecorder(iface)   # T57
        self.terrain = TerrainRecorder(iface)         # T83b6（地形の高さの格子）
        self.grid_probe = GT.GridTerrainProbe(iface)  # T83b8（格子から地形 3 成分を作り、記録の列 grid_* に出す）
        self.recorder.row_sources.append(lambda: self.grid_probe.latest)

    # ----- 補助関数 -----
    def _phase(self, phase):
        self.recorder.phase = phase
        self.iface.set_phase(phase)

    def _lift_control(self, h_target):
        err = h_target - self.iface.blade["edge_z"]
        u = float(np.clip(C.LIFT_KP * err, -C.LIFT_VMAX, C.LIFT_VMAX))
        self.iface.send_lift_velocity(C.LIFT_SIGN * u)
        return err

    @staticmethod
    def _validate_command(cmd, episode, t):
        """エピソードが返した指令を確かめる。不正なら InvalidCommand（機体を止めてから runner が送出する）"""
        where = f"{episode.name} の operation()（t = {t:.2f} s）"
        if not isinstance(cmd, Command):
            raise InvalidCommand(f"{where} が Command ではなく {type(cmd).__name__} を返しました")
        for field in ("speed", "yaw_rate"):
            v = getattr(cmd, field)
            if not isinstance(v, numbers.Real) or not math.isfinite(v):
                raise InvalidCommand(f"{where} の {field} が不正な値です: {v!r}")
        if cmd.depth is not None and (not isinstance(cmd.depth, numbers.Real) or not math.isfinite(cmd.depth)):
            raise InvalidCommand(f"{where} の depth が不正な値です: {cmd.depth!r}（排土板を上げるなら None）")
        return cmd

    def _clip_depth(self, depth):
        """目標深さを [DEPTH_MIN, DEPTH_MAX] に収める。None（排土板を上げる）はそのまま"""
        if depth is None:
            return None, False
        clipped = min(max(depth, C.DEPTH_MIN), C.DEPTH_MAX)
        return clipped, clipped != depth

    def _check_safety(self, stop_on_depth=True):
        """機体が危険な状態でないかを確かめる。危険なら機体を止めて SafetyStop を送出する。
        stop_on_depth=False のとき（排土板を上げる区間）は、深さの超過では止めずに最大値を記録する"""
        p, s = self.iface.pose, self._safety_ref
        reasons = []
        r = math.hypot(p["x"] - s["x"], p["y"] - s["y"])
        if C.SAFE_RADIUS is not None and r > C.SAFE_RADIUS:
            reasons.append(f"開始位置から {r:.1f} m 離れた（SAFE_RADIUS = {C.SAFE_RADIUS} m）")
        dpitch = math.degrees(abs(p["pitch"] - s["pitch"]))
        droll = math.degrees(abs(p["roll"] - s["roll"]))
        if C.MAX_TILT_DEG is not None and max(dpitch, droll) > C.MAX_TILT_DEG:
            reasons.append(f"機体が傾いた（ピッチ {dpitch:.1f}°、ロール {droll:.1f}°、上限 {C.MAX_TILT_DEG}°）")
        depth = s["h0"] - self.iface.blade["edge_z"]
        if C.MAX_ACTUAL_DEPTH is not None and depth > C.MAX_ACTUAL_DEPTH:
            if stop_on_depth:
                reasons.append(f"排土板が深く入り込んだ（{depth * 100:.1f} cm、上限 {C.MAX_ACTUAL_DEPTH * 100:.0f} cm）")
            else:
                prev = self._depth_over_max
                self._depth_over_max = depth if prev is None else max(prev, depth)
        if reasons:
            self.iface.stop_all()
            raise SafetyStop("安全のため停止しました：" + "、".join(reasons))

    def _sleep(self, stop_on_depth=True):
        """制御周期だけ待つ。そのたびに、機体が危険な状態でないかを確かめる"""
        self._check_safety(stop_on_depth)
        self.iface.sleep_sim(C.CONTROL_PERIOD)

    def _measure_ground(self, duration=0.5, grid_timeout=2.0):
        """刃先の前の地面の高さ h0 を測る。

        h0：soil_truth の ground_ahead を duration 秒の間 50 Hz で読んだ中央値（今の制御の基準）。
        h0_grid（T83b8 段1、並べて比べるだけ）：同じ duration 秒の間に届いた terrain_truth の格子それぞれで、
        ground_ahead と同じ点（刃先の中点から前方 0.5 m）の elevation を双一次補間した値の中央値。
        その間に格子が 1 つも届かなければ、次の格子を grid_timeout 秒まで待ち、待った時間（シミュレーション時刻）を返す。
        返り値 (h0, {"h0_grid", "h0_grid_n", "h0_grid_wait"})
        """
        vals, gvals = [], []
        last_stamp = None

        def read_grid():
            nonlocal last_stamp
            tr, b, p = self.iface.terrain, self.iface.blade, self.iface.pose
            if tr is None or b is None or p is None or tr["stamp"] == last_stamp:
                return
            last_stamp = tr["stamp"]
            gx, gy = GT.h0_point(b["edge_x"], b["edge_y"], p["yaw"])
            gvals.append(GT.bilinear(tr, gx, gy))

        t0 = self.iface.now()
        # 窓より前に届いていた格子は数えない
        last_stamp = (self.iface.terrain or {}).get("stamp")
        while self.iface.now() - t0 < duration:
            vals.append(self.iface.blade.get("ground_ahead", float("nan")))
            read_grid()
            self.iface.sleep_sim(0.02)
        t_end = self.iface.now()
        while not gvals and self.iface.now() - t_end < grid_timeout:
            read_grid()
            if not gvals:
                self.iface.sleep_sim(0.02)
        wait = (self.iface.now() - t_end) if gvals else math.nan
        h0 = float(np.nanmedian(vals)) if vals else float("nan")
        if not math.isfinite(h0):
            raise RuntimeError("ground_ahead が取得できません（BladeStatePublisher を確認）")
        g = np.asarray(gvals, float)
        h0_grid = float(np.nanmedian(g)) if np.isfinite(g).any() else math.nan
        if not math.isfinite(h0_grid):
            self.iface.get_logger().warn("terrain_truth の格子から h0_grid を求められませんでした（格子が届かない・範囲の外）")
        return h0, {"h0_grid": h0_grid, "h0_grid_n": int(np.isfinite(g).sum()), "h0_grid_wait": wait}

    def _observe(self, t0, h0, x0, y0):
        b, p = self.iface.blade, self.iface.pose
        return Observation(
            t=self.iface.now() - t0,
            distance=math.hypot(p["x"] - x0, p["y"] - y0),
            speed=p["v_forward"],          # 前進方向の速度（前進で正、後退で負）
            edge_z=b["edge_z"], ground_h0=h0, depth=h0 - b["edge_z"], blade=dict(b))

    @staticmethod
    def _check_soil(episode, st):
        """要求した材料パラメータが AGX に反映されたかを、Unity が読み戻した値で確かめる。
        None（Unity 側の値のまま）の項目は確かめない"""
        s = episode.soil
        checks = [("cohesion", s.cohesion, 1.0), ("friction_angle_deg", s.friction_angle_deg, 0.01),
                  ("density", s.density, 0.5)]
        if s.swell_factor is not None:
            checks.append(("swell_factor", s.swell_factor, 1e-3))
        if s.youngs_modulus is not None:
            checks.append(("youngs_modulus", s.youngs_modulus, 1.0))
        # AGX は float で保持するので、0.0833 は 0.0833000019… として読み戻される（許容差 1e-6 で十分）
        if s.hardening_ke is not None:
            checks.append(("hardening_ke", s.hardening_ke, 1e-6))
        if s.hardening_ne is not None:
            checks.append(("hardening_ne", s.hardening_ne, 1e-6))
        # maxDensity は、上書き（実験用の max_density）がなければ Unity が MAX_DENSITY_PER_DENSITY × ρ にする（案D）
        max_density = getattr(s, "max_density", None)
        checks.append(("max_density", max_density if max_density is not None
                       else C.MAX_DENSITY_PER_DENSITY * s.density, 0.5))
        for key, want, tol in checks:
            got = st.get(key)
            if got is None or abs(got - want) > tol + 1e-6 * abs(want):
                raise RuntimeError(f"{key} が反映されていません（要求 {want}, AGX {got}）")

    # ----- 本体 -----
    def run(self, episode, index, total, csv_path=None, on_tick=None):
        iface = self.iface

        # 実行できる条件か確認（Unity に依頼する前に判定する）
        if episode.REQUIRES_GRID_CONTROL and not (iface.status or {}).get("grid_control_enabled"):
            raise SkipEpisode("Unity 側で AGX_GRID_CONTROL が無効です")

        # 0. シーンの読み込み直し（新しいシーンのトピックがそろうまで待つ）
        self._phase("reloading")
        iface.reload_scene()
        iface.sleep_sim(C.RELOAD_SETTLE)          # AGX の地形などの初期化を待つ

        # 1. 設定（土質・地形の加工）
        st = iface.setup_episode(episode, index, total)
        self._check_soil(episode, st)
        if episode.terrain_ops() and not st.get("ops_applied"):
            raise SkipEpisode(f"地形の加工が適用されませんでした（Unity のエラー: {st.get('error')}）")
        iface.sleep_sim(C.SETTLE_TIME)            # 機体が着地して落ち着くのを待つ

        # 2. 基準の地面高さと開始位置
        h0, h0g = self._measure_ground()
        x0, y0 = iface.pose["x"], iface.pose["y"]
        # 安全確認の基準（開始時の位置・傾き・地面の高さ）
        self._safety_ref = {"x": x0, "y": y0, "h0": h0,
                            "pitch": iface.pose["pitch"], "roll": iface.pose["roll"]}
        self._depth_over_max = None   # 上げる区間で深さの上限を超えた場合の最大値 [m]
        labels = {
            "label_c": st.get("cohesion"),
            "label_phi": st.get("friction_angle_deg"),
            "label_rho0": st.get("density"),
            "label_swell": st.get("swell_factor"),
            "label_E0": st.get("youngs_modulus"),
            "label_KE": st.get("hardening_ke"),
            "label_NE": st.get("hardening_ne"),
            "label_maxDensity": st.get("max_density"),
        }
        meta = {"episode_index": index, "episode_name": episode.name, "seed": episode.seed}

        # 3. 記録開始
        if csv_path:
            self.recorder.start(csv_path, h0, (x0, y0), labels, meta, constants=h0g)
            # 地形の高さの格子（/sim/terrain_truth、T83b6）を同じ範囲で <名前>_terrain.npz に記録する
            self.terrain.start(os.path.splitext(csv_path)[0] + "_terrain.npz",
                               phase_fn=lambda: self.recorder.phase)
            # 締固めの記録は、Unity の CompactionProbe が phase "lowering" から送り始める。
            # setup の request_id が一致するものだけを保存するので、前のエピソードの記録は混ざらない
            if episode.RECORD_COMPACTION:
                comp_path = os.path.splitext(csv_path)[0] + "_compaction.csv"
                self.compaction.start(comp_path, st.get("request_id"))
            # 高さのグリッド（T57）も、Unity の HeightGridProbe が phase "lowering" から送り始める
            if episode.RECORD_HEIGHT_GRID:
                grid_path = os.path.splitext(csv_path)[0] + "_heightgrid.csv"
                self.heightgrid.start(grid_path, st.get("request_id"))
        summary = {
            "ground_h0": h0, **h0g, **labels,
            # 開始位置・向き（読み込み直しで毎回同じ状態から始まっているかの記録）
            "start_x": x0, "start_y": y0, "start_yaw_deg": math.degrees(iface.pose["yaw"]),
        }
        try:
            # 4. 停止したまま排土板を初期深さまで下げる
            self._phase("lowering")
            t0 = iface.now()
            first = self._validate_command(episode.operation(self._observe(t0, h0, x0, y0)), episode, 0.0)
            d0, clipped = self._clip_depth(first.depth)
            if d0 is None:
                d0 = -C.RAISE_HEIGHT
            self.recorder.target_depth, self.recorder.depth_clipped = d0, clipped
            # 刃先が最初から目標の LOWER_TOLERANCE 以内にあっても、lowering を飛ばさない（T65）。
            # Unity の HeightGridProbe・CompactionProbe は phase "lowering" を見て記録を始めるので、
            # (1) MIN_LOWER_TIME 以上たち、(2) Unity の episode_status の phase が "lowering" になったと確かめ、
            # その後にシミュレーション時刻が1周期以上進んでから抜ける。LOWER_TIMEOUT はそのまま。
            MIN_LOWER_TIME = 0.2
            t_conf = None   # Unity の phase が "lowering" になったと確かめた時刻
            while iface.now() - t0 < C.LOWER_TIMEOUT:
                err = self._lift_control(h0 - d0)
                if t_conf is None:
                    stat = iface.status or {}
                    if stat.get("phase") == "lowering" and stat.get("request_id") == st.get("request_id"):
                        t_conf = iface.now()
                if (abs(err) < C.LOWER_TOLERANCE and iface.now() - t0 >= MIN_LOWER_TIME
                        and t_conf is not None and iface.now() - t_conf >= C.CONTROL_PERIOD):
                    break
                self._sleep()
            else:
                iface.get_logger().warn(
                    f"lowering が {C.LOWER_TIMEOUT} s で終わりませんでした"
                    f"（Unity の phase の確認: {'済' if t_conf is not None else '未'}）")

            # 5. 走行
            self._phase("running")
            t0 = iface.now()
            while True:
                obs = self._observe(t0, h0, x0, y0)
                if episode.is_done(obs):
                    break
                cmd = self._validate_command(episode.operation(obs), episode, obs.t)
                iface.send_vel(cmd.speed, cmd.yaw_rate)
                depth, clipped = self._clip_depth(cmd.depth)
                if depth is None:
                    depth = -C.RAISE_HEIGHT          # 排土板を上げる = 地面から RAISE_HEIGHT 上
                self.recorder.target_depth, self.recorder.depth_clipped = depth, clipped
                target = h0 - depth
                err = self._lift_control(target)
                if on_tick:
                    on_tick(obs, cmd, err)
                self._sleep()
            summary["run_time"] = obs.t
            summary["run_distance"] = obs.distance

            # 6. 停止して排土板を上げる
            self._phase("raising")
            self.recorder.target_depth, self.recorder.depth_clipped = -C.RAISE_HEIGHT, False
            iface.send_vel(0.0)
            t0 = iface.now()
            while iface.now() - t0 < C.RAISE_TIME:
                self._lift_control(h0 + C.RAISE_HEIGHT)
                self._sleep(stop_on_depth=False)   # 深く入っていても上げ続けるほうが安全
            iface.stop_all()
            summary["raise_depth_over_max"] = self._depth_over_max
        except BaseException:
            # エラーや Ctrl+C で止まった場合は、最後の記録を待たずに締固めの CSV を閉じる
            self.compaction.finish(timeout=0)
            self.heightgrid.finish(timeout=0)
            raise
        finally:
            # 7. 記録終了（エラーや Ctrl+C で止まった場合も必ず実行する）
            summary.update(self.recorder.stop())
            summary.update(self.terrain.stop())
            iface.stop_all()

        # done にすると、Unity の CompactionProbe が最後の記録（final）を送る。それを受け取ってから閉じる
        self._phase("done")
        summary.update(self.compaction.finish(timeout=3.0))
        summary.update(self.heightgrid.finish(timeout=3.0))
        return summary