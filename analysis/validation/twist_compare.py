"""T83b4 段3：global_pose の twist と、位置の差分（窓 0.1 s、T83b4 より前の bull_ope と同じ計算）を並べて CSV に残す。

使い方（コンテナ内）:
  python3 analysis/validation/twist_compare.py --out <csv> --duration 200        # 記録だけ（collect_data の裏で動かす）
  python3 analysis/validation/twist_compare.py --out <csv> --drive               # 前進→停止→後退→左旋回→右旋回 を自分で走らせる

列：t（global_pose の stamp）, phase（episode_status、--drive では区間の名前）, cmd_v, cmd_w（cmd_vel を受けた最新値）,
    tw_fwd, tw_lat, tw_wz（twist。wz は world の z）, df_fwd, df_lat, df_wz（差分）, spr_r, spr_l（スプロケットの角速度 [rad/s]）
"""
import argparse
import csv
import json
import math
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import String

NS = '/d37pxi_24'
WINDOW = 0.1
DRIVE = [  # (名前, v [m/s], w [rad/s], 秒)
    ('stop0', 0.0, 0.0, 3.0),
    ('forward', 0.5, 0.0, 10.0),
    ('stop1', 0.0, 0.0, 4.0),
    ('backward', -0.5, 0.0, 10.0),
    ('stop2', 0.0, 0.0, 4.0),
    ('left', 0.0, 0.0873, 8.0),
    ('stop3', 0.0, 0.0, 4.0),
    ('right', 0.0, -0.0873, 8.0),
    ('stop4', 0.0, 0.0, 4.0),
]


def quat_rotate(q, v):
    x, y, z = v
    tx, ty, tz = 2 * (q.y * z - q.z * y), 2 * (q.z * x - q.x * z), 2 * (q.x * y - q.y * x)
    return (x + q.w * tx + (q.y * tz - q.z * ty), y + q.w * ty + (q.z * tx - q.x * tz), z + q.w * tz + (q.x * ty - q.y * tx))


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


class Logger(Node):
    def __init__(self, path):
        super().__init__('twist_compare')
        self.f = open(path, 'w', newline='')
        self.w = csv.writer(self.f)
        self.w.writerow(['t', 'phase', 'cmd_v', 'cmd_w', 'tw_fwd', 'tw_lat', 'tw_wz', 'df_fwd', 'df_lat', 'df_wz', 'spr_r', 'spr_l'])
        self.phase, self.cmd, self.spr, self.hist = '', (0.0, 0.0), (math.nan, math.nan), []
        self.pub = self.create_publisher(Twist, f'{NS}/cmd_vel', 10)
        self.create_subscription(Odometry, f'{NS}/global_pose', self.on_pose, 100)
        self.create_subscription(Twist, f'{NS}/cmd_vel', lambda m: setattr(self, 'cmd', (m.linear.x, m.angular.z)), 50)
        self.create_subscription(JointState, f'{NS}/joint_states', self.on_joints, 50)
        self.create_subscription(String, '/sim/episode_status', self.on_status, 10)
        self.drive_phase = None

    def on_status(self, m):
        try:
            self.phase = json.loads(m.data).get('phase', '')
        except json.JSONDecodeError:
            pass

    def on_joints(self, m):
        d = dict(zip(m.name, m.velocity))
        self.spr = (d.get('right_track', math.nan), d.get('left_track', math.nan))

    def on_pose(self, m):
        t = m.header.stamp.sec + m.header.stamp.nanosec * 1e-9
        p, q = m.pose.pose.position, m.pose.pose.orientation
        yaw = yaw_of(q)
        if self.hist and t < self.hist[-1][0]:
            self.hist.clear()
        if not self.hist or t > self.hist[-1][0]:
            self.hist.append((t, p.x, p.y, yaw))
        self.hist = [h for h in self.hist if t - h[0] < 1.0]
        old = next((h for h in reversed(self.hist) if t - h[0] >= WINDOW), None)
        df = (math.nan,) * 3
        if old:
            dt = t - old[0]
            vx, vy = (p.x - old[1]) / dt, (p.y - old[2]) / dt
            c, s = math.cos(yaw), math.sin(yaw)
            df = (c * vx + s * vy, -s * vx + c * vy, math.atan2(math.sin(yaw - old[3]), math.cos(yaw - old[3])) / dt)
        lin, ang = m.twist.twist.linear, m.twist.twist.angular
        wz = quat_rotate(q, (ang.x, ang.y, ang.z))[2]
        self.w.writerow([f'{t:.4f}', self.drive_phase or self.phase, *self.cmd, lin.x, lin.y, wz, *df, *self.spr])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--duration', type=float, default=60.0, help='記録だけのときの長さ [s]（実時間）')
    ap.add_argument('--drive', action='store_true')
    a = ap.parse_args()
    rclpy.init()
    n = Logger(a.out)
    try:
        if a.drive:
            for name, v, w, dur in DRIVE:
                n.drive_phase = name
                t_end = time.time() + dur
                while time.time() < t_end:
                    msg = Twist()
                    msg.linear.x, msg.angular.z = v, w
                    n.pub.publish(msg)
                    rclpy.spin_once(n, timeout_sec=0.05)
        else:
            t_end = time.time() + a.duration
            while time.time() < t_end:
                rclpy.spin_once(n, timeout_sec=0.05)
    except KeyboardInterrupt:
        pass
    finally:
        if a.drive:
            for _ in range(10):
                n.pub.publish(Twist())
                time.sleep(0.05)
        n.f.close()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
