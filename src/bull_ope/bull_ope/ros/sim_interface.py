"""
シミュレータ(OperaSim-AGX)との ROS2 通信をまとめたノード
"""

import json
import math
import threading
import time

from com3_msgs.msg import FluidPressureArray, JointCmd
from geometry_msgs.msg import Twist
from grid_map_msgs.msg import GridMap
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.parameter import Parameter
from sensor_msgs.msg import Imu, JointState
from std_msgs.msg import Float64MultiArray, String

import numpy as np

from .. import config as C


def quat_to_rpy(q):
    roll = math.atan2(2 * (q.w * q.x + q.y * q.z), 1 - 2 * (q.x ** 2 + q.y ** 2))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (q.w * q.y - q.z * q.x))))
    yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2))
    return roll, pitch, yaw


def quat_rotate(q, v):
    """四元数 q で 3 次元のベクトル v を回す（q v q*）。v は (x, y, z)"""
    x, y, z = v
    # t = 2 (q_v × v)、v' = v + w t + q_v × t
    tx = 2 * (q.y * z - q.z * y)
    ty = 2 * (q.z * x - q.x * z)
    tz = 2 * (q.x * y - q.y * x)
    return (x + q.w * tx + (q.y * tz - q.z * ty),
            y + q.w * ty + (q.z * tx - q.x * tz),
            z + q.w * tz + (q.x * ty - q.y * tx))


class ConnectionTimeout(TimeoutError):
    """Unity とのつながりに関わる時間切れ（読み込み直し・setup の応答・トピックの受信・シミュレーション時刻の停止）。

    collect_data はこれを受けたら、/sim/episode_status がまた届く（つなぎ直しが済む）のを見てから、そのエピソードを
    1 回だけやり直す（E3。notes decisions/2026-12-21_Endpointとrequest_idの直し方.md）。
    """


class SceneReloaded(ConnectionTimeout):
    """setup の後に Unity のシーンが読み込み直された（episode_status の boot_id が変わった）。

    Unity の RosConnectionWatchdog（U1）は、接続を作り直せないときシーンを読み込み直す。走行の途中で起きると、
    機体は開始位置に戻り、土質・地形の設定も消えるので、そのエピソードの記録は使えない。
    ConnectionTimeout の子なので、collect_data は E3 と同じく 1 回だけやり直す（T83b9 の確かめ）。
    """


class SimInterface(Node):
    def __init__(self):
        super().__init__("bull_ope", parameter_overrides=[Parameter("use_sim_time", value=True)])
        self.blade  = None  # blade_state と earthmoving_truth を同じ sim_time で合わせた最新値 {名前: 値}（T83b8）
        self.terrain = None  # terrain_truth（地形の高さの格子、GridMap）の最新値（_on_terrain の説明。T83b6）
        self.joints = None  # joint_states   の最新値 {"lift_joint_pos": …}
        self.pose   = None  # global_pose    の最新値 {"x": …}
        self.imu    = None  # upper_body_rot の最新値 {"imu_ax": …}（加速度だけ）
        self.main_pressure = None  # main_fluid_pressure の最新値 {"lift_up_main_pressure": …}
        self.status = None  # episode_status の最新値（dict）
        self.status_t = None  # episode_status を最後に受け取った時刻（time.monotonic()）
        self.run_name = None  # 実行の名前（setup の指令に入れ、Unity が Editor.log の setup の行に書く。R3）
        self.episode_boot_id = None   # setup が通ったときの boot_id（これが変わったらシーンが読み込み直された）
        self.setup_ids = []   # 送った setup の request_id（送った順。エピソードごとに使った番号を記録に残すため）

        self.cmd_vx = 0.0
        self.cmd_wz = 0.0
        self.cmd_lift = 0.0

        self.blade_listeners = []   # blade_state・earthmoving_truth が同じ sim_time でそろうたびに呼ぶ関数（記録用）
        self.terrain_listeners = [] # terrain_truth（地形の高さの格子）を受信するたびに呼ぶ関数（記録用。引数は self.terrain と同じ辞書。T83b6）
        # blade_state・earthmoving_truth の突き合わせ（T83b5 で blade_state・soil_state として作り、
        # T83b8 で相手を /sim/debug/soil_truth から /sim/earthmoving_truth に替えた）。
        # sim_time → 値の辞書。相手を待っているものだけを置く
        self._pend_blade = {}
        self._pend_soil = {}
        self._pair_lock = threading.Lock()
        self.pair_dropped = 0       # 相手が届かずに捨てた sim_time の数（reset_pair_dropped で 0 に戻す）
        self._twist_zero_since = None   # 走行の指令が 0 でないのに twist がすべて 0 になり始めた時刻（古い Unity の検出）
        self.twist_error = None         # 古い Unity（twist が 0 のまま）と判断したときの説明
        self._request_id = int(time.time()) % 100000

        self.create_subscription(Float64MultiArray, C.TOPIC_BLADE_STATE, self._on_blade, 50)
        self.create_subscription(Float64MultiArray, C.TOPIC_EARTHMOVING_TRUTH, self._on_soil, 50)
        self.create_subscription(GridMap, C.TOPIC_TERRAIN_TRUTH, self._on_terrain, 10)
        self.create_subscription(JointState, C.TOPIC_JOINT_STATES, self._on_joints, 50)
        self.create_subscription(Odometry, C.TOPIC_POSE, self._on_pose, 50)
        self.create_subscription(Imu, C.TOPIC_IMU, self._on_imu, 50)
        self.create_subscription(FluidPressureArray, C.TOPIC_MAIN_PRESSURE, self._on_main_pressure, 50)
        self.create_subscription(String, C.TOPIC_EPISODE_STATUS, self._on_status, 10)
        self.pub_vel = self.create_publisher(Twist, C.TOPIC_CMD_VEL, 10)
        self.pub_blade = self.create_publisher(JointCmd, C.TOPIC_BLADE_CMD, 10)
        self.pub_episode = self.create_publisher(String, C.TOPIC_EPISODE_CMD, 10)

    # ----- 受信 -----
    @staticmethod
    def _named(msg):
        if msg.layout.dim and msg.layout.dim[0].label:
            names = msg.layout.dim[0].label.split(",")
        else:
            names = [f"v{i}" for i in range(len(msg.data))]
        return dict(zip(names, msg.data))

    def _on_blade(self, msg):
        self._pair(self._named(msg), self._pend_blade, self._pend_soil, mine_first=True)

    def _on_soil(self, msg):
        self._pair(self._named(msg), self._pend_soil, self._pend_blade, mine_first=False)

    def _pair(self, d, mine, other, mine_first):
        """blade_state・earthmoving_truth を sim_time で突き合わせる（T83b5。相手は T83b8 で debug/soil_truth から替えた）。

        Unity は 2 つを同じステップで同じ sim_time を入れて送る。相手がそろったら、
        blade_state の値 → earthmoving_truth の値（sim_time を除く）の順に合わせた辞書を self.blade に入れ、
        blade_listeners を呼ぶ。
        そろった sim_time より前で相手を待っているものは、もう相手が来ないとみなして捨て、pair_dropped に数える。
        """
        t = d.get("sim_time")
        if t is None:
            self.get_logger().warn("blade_state・earthmoving_truth に sim_time がありません", throttle_duration_sec=5.0)
            return
        with self._pair_lock:
            o = other.pop(t, None)
            if o is None:
                mine[t] = d
                if len(mine) > 50:   # 相手が来ないまま溜まり続けないようにする
                    self._drop(mine, min(mine))
                return
            for pend in (mine, other):
                for k in [k for k in pend if k < t]:
                    self._drop(pend, k)
        blade, soil = (d, o) if mine_first else (o, d)
        merged = dict(blade)
        merged.update((k, v) for k, v in soil.items() if k != "sim_time")
        self.blade = merged
        for cb in list(self.blade_listeners):
            cb(merged)

    def _drop(self, pend, t):
        del pend[t]
        self.pair_dropped += 1
        self.get_logger().warn(f"blade_state・earthmoving_truth の片方しか届かなかった sim_time {t:.3f} を捨てました"
                               f"（このエピソードで {self.pair_dropped} 個目）", throttle_duration_sec=1.0)

    def reset_pair_dropped(self):
        """捨てた sim_time の数を 0 に戻す（記録の始めに呼ぶ）"""
        self.pair_dropped = 0

    @staticmethod
    def _grid_layer(arr, rows, cols, outer, inner):
        """grid_map の層（Float32MultiArray）を (rows, cols) の配列にする。

        grid_map の約束：dim[0] が "column_index" なら列優先（data[col * rows + row]）、"row_index" なら行優先。
        行は x が減る向き、列は y が減る向き（添字 (0, 0) が +x・+y の隅）。
        outer_start_index・inner_start_index（環状バッファの始まり。Unity は 0）が 0 でなければ、(0, 0) が先頭に来るよう回す。
        """
        data = np.asarray(arr.data, dtype=np.float32)[arr.layout.data_offset:arr.layout.data_offset + rows * cols]
        if arr.layout.dim and arr.layout.dim[0].label == "row_index":
            m = data.reshape(rows, cols)
        else:
            m = data.reshape(cols, rows).T
        if outer or inner:
            m = np.roll(m, (-int(outer), -int(inner)), axis=(0, 1))
        return np.ascontiguousarray(m)

    def _on_terrain(self, msg):
        """terrain_truth（地形の高さの格子、grid_map_msgs/GridMap）を受信する（T83b6）。

        self.terrain = {"stamp": 物理の時刻 [s], "frame_id", "resolution", "length_x", "length_y",
                        "center_x", "center_y", "rows", "cols",
                        "x": 行ごとのマスの中心の x（rows,）, "y": 列ごとのマスの中心の y（cols,）,
                        "layers": {層の名前: (rows, cols) の float32 の配列}}
        x・y は frame_id（world、FLU）の座標。行 r の x = center_x + (rows − 1)/2·res − r·res（列の y も同じ）。
        """
        info = msg.info
        res = info.resolution
        rows = int(round(info.length_x / res))
        cols = int(round(info.length_y / res))
        cx, cy = info.pose.position.x, info.pose.position.y
        layers = {}
        for name, arr in zip(msg.layers, msg.data):
            try:
                layers[name] = self._grid_layer(arr, rows, cols, msg.outer_start_index, msg.inner_start_index)
            except ValueError as e:
                self.get_logger().warn(f"terrain_truth の層 {name} を読めません: {e}", throttle_duration_sec=5.0)
                return
        t = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        d = {"stamp": t, "frame_id": msg.header.frame_id, "resolution": res,
             "length_x": info.length_x, "length_y": info.length_y, "center_x": cx, "center_y": cy,
             "rows": rows, "cols": cols,
             "x": cx + 0.5 * (rows - 1) * res - res * np.arange(rows),
             "y": cy + 0.5 * (cols - 1) * res - res * np.arange(cols),
             "layers": layers}
        self.terrain = d
        for cb in list(self.terrain_listeners):
            cb(d)

    def _on_joints(self, msg):
        d = {}
        for i, n in enumerate(msg.name):
            if i < len(msg.position):
                d[f"{n}_pos"] = msg.position[i]
            if i < len(msg.velocity):
                d[f"{n}_vel"] = msg.velocity[i]
            if i < len(msg.effort):
                d[f"{n}_effort"] = msg.effort[i]
        self.joints = d

    def _on_pose(self, msg):
        """global_pose を受信する。

        速度は twist（Unity が AGX の剛体の速度から埋める。点は pose と同じ、座標は base_link の FLU）から取る（T83b4）。
        v_forward・v_lateral は twist の linear.x・linear.y、vx・vy・vz と wz は twist を姿勢で world に回したもの。
        twist が 0 のままの古い Unity は、走行の指令が 0 でないのに TWIST_ZERO_TIMEOUT 秒すべて 0 なら
        twist_error に記録し、次の走行の指令（send_vel）で止める。
        """
        p, q = msg.pose.pose.position, msg.pose.pose.orientation
        roll, pitch, yaw = quat_to_rpy(q)
        t = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        lin, ang = msg.twist.twist.linear, msg.twist.twist.angular

        vx, vy, vz = quat_rotate(q, (lin.x, lin.y, lin.z))
        wz = quat_rotate(q, (ang.x, ang.y, ang.z))[2]
        v_forward, v_lateral = lin.x, lin.y

        self._check_twist_alive(t, (lin.x, lin.y, lin.z, ang.x, ang.y, ang.z))
        self.pose = dict(x=p.x, y=p.y, z=p.z, roll=roll, pitch=pitch, yaw=yaw,
                         vx=vx, vy=vy, vz=vz, wz=wz, v_forward=v_forward, v_lateral=v_lateral,
                         pose_stamp=t)

    def _check_twist_alive(self, t, twist):
        """走行の指令が 0 でないのに twist がすべて 0 のまま続いたら、古い Unity とみなす"""
        moving_cmd = self.cmd_vx != 0.0 or self.cmd_wz != 0.0
        if not moving_cmd or any(v != 0.0 for v in twist):
            self._twist_zero_since = None
            return
        if self._twist_zero_since is None or t < self._twist_zero_since:
            self._twist_zero_since = t
        elif t - self._twist_zero_since >= C.TWIST_ZERO_TIMEOUT and self.twist_error is None:
            self.twist_error = (f"走行の指令（v {self.cmd_vx:g} m/s・w {self.cmd_wz:g} rad/s）が 0 でないのに、"
                                f"global_pose の twist が {C.TWIST_ZERO_TIMEOUT:g} s すべて 0 です。"
                                "Unity の BulldozerGlobalPosePublisher が twist を埋める版（T83b4）か確認してください")
            self.get_logger().error(self.twist_error)

    def _on_imu(self, msg):
        """upper_body_rot（車体の IMU）の加速度を受信する。

        IMU の座標（body_link の FLU）で、重力を含む比力 [m/s²]（止まっているとき z が約 +9.81）。
        姿勢・角速度は global_pose と重なるので使わない。
        """
        a = msg.linear_acceleration
        self.imu = dict(imu_ax=a.x, imu_ay=a.y, imu_az=a.z)

    def _on_main_pressure(self, msg):
        """main_fluid_pressure（シリンダのメイン圧 [Pa]）を受信する。

        Unity は |拘束の軸の力| ÷ 受圧面積で求める（寸法は本家の既定値 0.1 m・0.05 m）。
        各シリンダの [押す側, 引く側] のうち、力の向きと逆の側は 0。
        """
        vals = [a.fluid_pressure for a in msg.array]
        self.main_pressure = {n: (vals[i] if i < len(vals) else math.nan)
                              for i, n in enumerate(C.MAIN_PRESSURE_NAMES)}

    def _on_status(self, msg):
        try:
            self.status = json.loads(msg.data)
            self.status_t = time.monotonic()
        except json.JSONDecodeError:
            self.get_logger().warn(f"episode_status を解釈できません: {msg.data[:200]}")

    def agx_versions(self):
        """Unity の episode_status に載っている AGX Dynamics・AGXUnity の版（T82）。
        古い SimEpisodeManager（版を送らない）なら None を返す"""
        st = self.status or {}
        return {"agx_version": st.get("agx_version"), "agxunity_version": st.get("agxunity_version")}

    # ----- 時間 -----
    def now(self):
        """シミュレーション時刻 [s]"""
        return self.get_clock().now().nanoseconds * 1e-9

    def sleep_sim(self, sec):
        """シミュレーション時刻で sec [s] 待つ。時刻が実時間で C.SIM_STALL_TIMEOUT [s] 進まなければ ConnectionTimeout
        （T83b9：Unity とのつながりが切れると /clock が止まり、上限なしに待ち続けていた）"""
        self.check_scene()
        t0 = last = self.now()
        last_change = time.monotonic()
        while True:
            self.check_scene()
            t = self.now()
            if t - t0 >= sec:
                return
            if t != last:
                last, last_change = t, time.monotonic()
            elif time.monotonic() - last_change > C.SIM_STALL_TIMEOUT:
                raise ConnectionTimeout(f"シミュレーション時刻が {C.SIM_STALL_TIMEOUT:g} s（実時間）進みません（Unity とのつながりを確認）")
            time.sleep(0.005)

    def check_scene(self):
        """setup の後に boot_id が変わっていたら SceneReloaded（読み込み直しの指令を送ってから setup までは見ない）"""
        if self.episode_boot_id is None:
            return
        now = (self.status or {}).get("boot_id")
        if now is not None and now != self.episode_boot_id:
            old, self.episode_boot_id = self.episode_boot_id, None
            raise SceneReloaded(f"Unity のシーンが読み込み直されました（boot_id {old} → {now}）。このエピソードの記録は使えません")

    def wait_status_resumed(self, since, timeout):
        """time.monotonic() で since より後に /sim/episode_status が届くのを待つ（E3）。

        届いたら（つなぎ直しが済んだら。boot_id が新しくなっても、前の boot_id のままでもよい）すぐに、
        since からかかった時間 [s] を返す。timeout [s]（実時間）までに届かなければ None。
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            t = self.status_t
            if t is not None and t > since:
                return t - since
            time.sleep(0.05)
        return None

    def wait_ready(self, timeout=30.0):
        """blade_state・earthmoving_truth（の組） / terrain_truth（地形の格子） / joint_states / global_pose / episode_status が届き、
        /sim/episode_cmd の送信が Unity 側とつながるまで待つ"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            missing = [n for n, v in [("blade_state・earthmoving_truth", self.blade), ("terrain_truth（地形の格子）", self.terrain),
                                      ("joint_states", self.joints),
                                      ("global_pose", self.pose), ("episode_status", self.status)]
                       if v is None]
            # 送信者が相手とつながる前に送ったメッセージは捨てられる（新しいプロセスの最初の reload が届かない）。
            # Unity 側（ROS-TCP-Endpoint）が /sim/episode_cmd を購読していることを確かめてから進む
            if self.pub_episode.get_subscription_count() == 0:
                missing.append("episode_cmd の購読（Unity 側）")
            if not missing:
                return
            self.get_logger().info(f"受信待ち: {', '.join(missing)}", throttle_duration_sec=2.0)
            time.sleep(0.1)
        raise ConnectionTimeout(f"トピックが届きません: {missing}。Unity が Play 中か確認してください")

    # ----- 送信 -----
    @staticmethod
    def _check_finite(name, *values):
        """NaN・無限大の指令を OperaSim に送らない（送る前に例外にする）"""
        for v in values:
            if not math.isfinite(v):
                raise ValueError(f"{name} に有限でない値を送ろうとしました: {values}")

    def send_vel(self, v, w=0.0):
        self._check_finite("cmd_vel", float(v), float(w))
        if self.twist_error and (v != 0.0 or w != 0.0):   # 停止の指令は通す
            raise RuntimeError(self.twist_error)
        self.cmd_vx = float(v)
        self.cmd_wz = float(w)
        msg = Twist()
        msg.linear.x = self.cmd_vx
        msg.angular.z = self.cmd_wz
        self.pub_vel.publish(msg)

    def send_lift_velocity(self, u):
        """lift_joint に速度指令を送る（tilt と angle は速度 0 で保持）。

        OperaSim の BulldozerInput.SetCommands() は joint_name を見ず、
        配列の [0]=lift, [1]=tilt, [2]=angle の順番で値を読むため、必ず3要素で送る。
        """
        self._check_finite("blade_cmd", float(u))
        self.cmd_lift = float(u)
        msg = JointCmd()
        msg.joint_name = ["lift_joint", "tilt_joint", "angle_joint"]   # 参考情報（OperaSim 側では未使用）
        msg.control_type = 1  # 0:position, 1:velocity, 2:effort
        msg.position = [0.0, 0.0, 0.0]
        msg.velocity = [self.cmd_lift, 0.0, 0.0]
        msg.effort = [0.0, 0.0, 0.0]
        self.pub_blade.publish(msg)

    def stop_all(self):
        """車体の速度とブレードの操作を停止させる"""
        self.send_vel(0.0)
        self.send_lift_velocity(0.0)

    def setup_episode(self, episode, index, total):
        """土質パラメータの設定・地形のリセット・地形の加工を Unity に依頼し、完了の応答を返す"""
        self._request_id += 1
        rid = self._request_id
        self.setup_ids.append(rid)
        cmd = {
            "command": "setup",
            "request_id": rid,
            "run_name": self.run_name or "",   # R3：Editor.log の setup の行を (run, request_id) で引けるようにする
            "episode_name": episode.name,
            "episode_index": int(index),
            "total_episodes": int(total),
            "phase": "setup",
            "soil": episode.soil.to_msg_dict(),
            "terrain_ops": [op.to_msg_dict() for op in episode.terrain_ops()],
        }
        msg = String(data=json.dumps(cmd))
        deadline = time.monotonic() + C.SETUP_TIMEOUT
        next_send = 0.0
        while time.monotonic() < deadline:
            if time.monotonic() >= next_send:   # 取りこぼし対策で1秒ごとに再送（Unity 側で重複は無視）
                self.pub_episode.publish(msg)
                next_send = time.monotonic() + 1.0
            st = self.status
            if st and st.get("request_id") == rid:
                if st.get("error"):
                    raise RuntimeError(f"Unity でエラー: {st['error']}")
                self.episode_boot_id = st.get("boot_id")
                return st
            time.sleep(0.05)
        raise ConnectionTimeout("Unity から設定完了の応答がありません（SimEpisodeManager を確認）")

    def reload_scene(self, timeout=None):
        """Unity にシーンの読み込み直しを依頼し、新しいシーンのトピックがそろうまで待つ。

        Unity の SimEpisodeManager は起動のたびに新しい boot_id を作って状態に含めるので、
        boot_id が変わったことで「新しいシーンが立ち上がった」と判断する。
        """
        timeout = C.RELOAD_TIMEOUT if timeout is None else timeout
        self.episode_boot_id = None   # ここからは boot_id が変わるのが正しい
        old = (self.status or {}).get("boot_id")
        if old is None:
            raise RuntimeError("episode_status に boot_id がありません（Unity の SimEpisodeManager を更新してください）")
        self.pub_episode.publish(String(data=json.dumps({"command": "reload"})))

        deadline = time.monotonic() + timeout
        while True:
            st = self.status
            if st and st.get("boot_id") not in (None, old):
                break
            if time.monotonic() > deadline:
                raise ConnectionTimeout("シーンの読み込み直しが完了しません（Unity の Console を確認）")
            time.sleep(0.05)

        # 古いシーンの値を捨て、新しいシーンの値がそろうまで待つ
        self.blade = self.joints = self.pose = self.imu = self.main_pressure = self.terrain = None
        with self._pair_lock:
            self._pend_blade.clear()
            self._pend_soil.clear()
        self._twist_zero_since = None
        self.cmd_vx = self.cmd_wz = self.cmd_lift = 0.0
        self.wait_ready(timeout=max(1.0, deadline - time.monotonic()))

    def set_phase(self, phase):
        """Unity の表示ウィンドウに出す進行状況を更新する"""
        self.pub_episode.publish(String(data=json.dumps({"command": "phase", "phase": phase})))