"""T83b4 段1：global_pose の twist の符号を確かめる（Play 中に実行）。

cmd_vel を 20 Hz で送り、前進 → 停止 → 後退 → 停止 → 左旋回 → 停止 → 右旋回 → 停止 と動かす。
各区間の後半で、twist（base_link の FLU）と、位置の差分（窓 0.1 s、world→車体）の平均を出す。
"""
import math
import time
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry

NS = '/d37pxi_24'
PHASES = [  # (名前, v [m/s], w [rad/s], 秒)
    ('stop0', 0.0, 0.0, 2.0),
    ('forward', 0.5, 0.0, 5.0),
    ('stop1', 0.0, 0.0, 3.0),
    ('backward', -0.5, 0.0, 5.0),
    ('stop2', 0.0, 0.0, 3.0),
    ('left', 0.0, 0.0873, 6.0),
    ('stop3', 0.0, 0.0, 3.0),
    ('right', 0.0, -0.0873, 6.0),
    ('stop4', 0.0, 0.0, 3.0),
]


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


class Check(Node):
    def __init__(self):
        super().__init__('twist_sign_check')
        self.pub = self.create_publisher(Twist, f'{NS}/cmd_vel', 10)
        self.create_subscription(Odometry, f'{NS}/global_pose', self.on_pose, 50)
        self.phase = None
        self.rows = []   # (phase, t, lin.x, lin.y, ang.z, dv_fwd, dv_lat, dwz)
        self.hist = []

    def on_pose(self, m):
        t = m.header.stamp.sec + m.header.stamp.nanosec * 1e-9
        p = m.pose.pose.position
        yaw = yaw_of(m.pose.pose.orientation)
        self.hist.append((t, p.x, p.y, yaw))
        self.hist = [h for h in self.hist if t - h[0] < 1.0]
        old = next((h for h in reversed(self.hist) if t - h[0] >= 0.1), None)
        dv = (math.nan,) * 3
        if old:
            dt = t - old[0]
            vx, vy = (p.x - old[1]) / dt, (p.y - old[2]) / dt
            dyaw = math.atan2(math.sin(yaw - old[3]), math.cos(yaw - old[3]))
            c, s = math.cos(yaw), math.sin(yaw)
            dv = (c * vx + s * vy, -s * vx + c * vy, dyaw / dt)
        tw = m.twist.twist
        self.rows.append((self.phase, t, tw.linear.x, tw.linear.y, tw.angular.z, *dv))


def main():
    rclpy.init()
    n = Check()
    try:
        for name, v, w, dur in PHASES:
            n.phase = name
            t_end = time.time() + dur
            while time.time() < t_end:
                msg = Twist()
                msg.linear.x, msg.angular.z = v, w
                n.pub.publish(msg)
                rclpy.spin_once(n, timeout_sec=0.05)
    finally:
        for _ in range(10):
            n.pub.publish(Twist())
            time.sleep(0.05)
    print(f'{"phase":9s} {"n":>4s} {"tw.lin.x":>9s} {"tw.lin.y":>9s} {"tw.ang.z":>9s} {"df.fwd":>9s} {"df.lat":>9s} {"df.wz":>9s}')
    for name, *_ in PHASES:
        r = [x for x in n.rows if x[0] == name]
        r = r[len(r) // 2:]  # 後半だけ
        if not r:
            print(name, 'no data')
            continue
        mean = lambda k: sum(x[k] for x in r if not math.isnan(x[k])) / max(1, sum(not math.isnan(x[k]) for x in r))
        print(f'{name:9s} {len(r):4d} ' + ' '.join(f'{mean(k):9.4f}' for k in range(2, 8)))
    rclpy.shutdown()


if __name__ == '__main__':
    main()
