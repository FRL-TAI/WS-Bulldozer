"""ROS のノードの始まりと終わりの処理（T83a3・T83a4）。

rclpy の信号の処理に任せると、Ctrl-C（SIGINT）で ROS の接続（context）が先に閉じられ、finally の停止の指令が
送れない（"publisher's context is invalid"）。SIGTERM では接続が閉じられるだけでプロセスが終わらない。
そこで rclpy の信号の処理を使わず、SIGINT・SIGTERM・SIGHUP を KeyboardInterrupt にして finally を通し、
停止の指令を送ってから閉じる。collect_data（T83a3、`00799d6`）と同じ手順を test_episode・estimate_demo で使う。
"""
import signal
import sys
import time

import rclpy
from rclpy.signals import SignalHandlerOptions


def init_without_signal_handlers():
    """rclpy を信号の処理なしで始め、SIGINT・SIGTERM・SIGHUP を KeyboardInterrupt にする。"""
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)

    def _interrupt(signum, frame):
        raise KeyboardInterrupt(f"signal {signum}")
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _interrupt)
    signal.signal(signal.SIGINT, signal.default_int_handler)


def send_stop(iface, repeat=3, interval=0.1):
    """停止の指令（走行の速度 0・旋回 0、排土板は速度の指令 0 でその場に保つ）を repeat 回、実時間 interval [s] おきに送る。"""
    for _ in range(repeat):
        iface.stop_all()
        time.sleep(interval)


def run_steps(*steps):
    """終わりの処理を順に行う。1 つが失敗しても残りは続ける。"""
    for step in steps:
        try:
            step()
        except Exception as e:
            print(f"終わりの処理で失敗: {e}", file=sys.stderr)


def close(iface, ex, phase=None, stop=True, before=()):
    """before の処理 → 停止の指令を 3 回 → phase の表示 → executor・ノード・rclpy を閉じる（T83a3 の順）。"""
    steps = list(before)
    if stop:
        steps.append(lambda: send_stop(iface))
    if phase is not None:
        steps.append(lambda: iface.set_phase(phase))
    steps += [lambda: ex.shutdown(timeout_sec=1.0),
              lambda: iface.destroy_node(),
              lambda: rclpy.shutdown()]
    run_steps(*steps)
