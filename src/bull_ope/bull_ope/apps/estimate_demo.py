"""推定の作業（12 cm・8.125 m）の後、刃を上げて開始位置へ後退しながら (i) で (c, φ) を推論する（T76）。

例：
  ros2 run bull_ope estimate_demo --points dirt_1 p012 p034            # 土を順に回す
  ros2 run bull_ope estimate_demo --points t76 --model t76 --tag t76   # T76 のモデル・dirt_1 と T66 のテストの 4 本
  ros2 run bull_ope estimate_demo --points t80                         # T79 のモデル（既定）・(2, 30)・(5, 35)・(8, 40)
  ros2 run bull_ope estimate_demo --off                                # パネルを消す（/estimation/state に off を送る）

流れ（1 本ごと）：
  1. 既存の EpisodeRunner で推定の作業を走らせる（T66 の ex_pinn と同じ動き。ただし 8.125 m で止める）。
     シーンの読み込み直しの前と lowering に入った時点で /estimation/state に maneuver を送る。
  2. runner が刃を上げ始めた時点（phase raising）で estimating を送る。
  3. runner が終わったら、刃を上げたまま後退で開始位置へ戻る。戻り始めたら、記録と同じ行（記録の CSV に書いた行そのもの）から
     bull_ope.estimation.features で 63 入力を作り、(i)（5 seed の平均）で推論して /estimation/soil に [c (Pa), φ (deg)] を送る。
  4. 開始位置（±0.2 m）に着いたら止めて realtime を送る（推定値はパネルに残る）。
記録：<out>/<実行名>/ に、ep*_<名前>.csv（既存の記録と同じ形。戻る間は記録しない）・*_terrain.npz・
  demo.jsonl（真値・推定値・入力・時刻）を書く。

決定：notes の decisions/2026-12-15_推定の作業の後に戻りながら(i)で推論する.md

【T80】--model に名前（t79〔既定、新しい範囲 c 0〜10 kPa・φ 25〜45°〕・t76〔T66 の範囲〕）か npz のパスを渡す。
出力の範囲（c_scale・phi0・phi_scale）は npz から読む。--points には T77 の基準点の名前（c2f30・c5f35・c8f40・c8f30）、
t78:pNNN（T78 の点）、t80（c2f30・c5f35・c8f40）も渡せる。真値がモデルの出力の範囲の外なら警告する。
"""
import argparse
import json
import math
import os
import threading
import time
from datetime import datetime

import numpy as np
from rclpy.executors import MultiThreadedExecutor
from std_msgs.msg import Float32MultiArray, String

from .. import config as C
from ..core.runner import EpisodeRunner
from ..episodes.sandbox import ex_pinn
from ..ros.shutdown import close, init_without_signal_handlers
from ..episodes.sandbox.ex_design import T77_REFS
from ..episodes.sandbox.ex_ident_flat_cut import BASE_SOIL
from ..estimation.features import INPUT_NAMES, ROW_COLS, build_features
from ..estimation.model import Estimator
from ..recording.json_utils import to_jsonable
from ..recording.recorder import Recorder

TOPIC_STATE = "/estimation/state"
TOPIC_SOIL = "/estimation/soil"
MODELS = {
    "t76": os.path.join(C.DATA_DIR, "pinn", "t76", "model_i.npz"),             # T66 の範囲（c 0〜30 kPa・φ 25〜50°）
    "t79": os.path.join(C.DATA_DIR, "pinn", "t79", "model_i", "model_i.npz"),  # 新しい範囲（c 0〜10 kPa・φ 25〜45°）
}
DEFAULT_MODEL = "t79"
T80_POINTS = ["c2f30", "c5f35", "c8f40"]
RETURN_SPEED = 0.5        # 後退の速さ [m/s]
RETURN_MIN_SPEED = 0.1    # 開始位置の手前で落とす速さの下限 [m/s]
RETURN_TOL = 0.2          # 開始位置に着いたとみなす、作業の向きに沿った残りの距離 [m]
RETURN_TIMEOUT = 40.0     # 戻りの時間の上限 [s]（シミュレーション時刻）
N_TEST_PICK = 4


# ---------------- エピソード ----------------
class DemoEpisode(ex_pinn._Pinn):
    """T66 の推定の作業と同じ動き（12 cm・0.5 m/s）。記録の終わりを 8.125 m にする（ここで刃を上げる）。
    name を持たないので一覧（collect_data --list）には出ない"""
    MAX_DISTANCE = ex_pinn.L_TASK

    def sample_params(self, rng):
        return {"depth": ex_pinn.DEPTH, "speed": ex_pinn.SPEED, "max_distance": self.MAX_DISTANCE, "point": self.POINT}


def demo_points(keys):
    """--points の指定 → [(名前, c [Pa], φ [deg])]。"t76" は dirt_1 と T66 のテストの添字の小さい順の 4 本、
    "t80" は T77 の基準点 c2f30・c5f35・c8f40。pNNN は T66 の点、t78:pNNN は T78 の点"""
    pts = {k: (c, phi) for k, c, phi in ex_pinn.t66_points()}
    pts78 = {f"t78:{k}": (c, phi) for k, c, phi in ex_pinn.points("t78")}
    if keys == ["t76"]:
        split = ex_pinn.split_t66()
        test = sorted(i for i, s in split.items() if s == "test")[:N_TEST_PICK]
        keys = ["dirt_1"] + [f"p{i:03d}" for i in test]
    elif keys == ["t80"]:
        keys = list(T80_POINTS)
    out = []
    for k in keys:
        if k == "dirt_1":
            out.append((k, BASE_SOIL["cohesion"], BASE_SOIL["friction_angle_deg"]))
        elif k in T77_REFS:
            out.append((k, *T77_REFS[k]))
        elif k in pts:
            out.append((k, *pts[k]))
        elif k in pts78:
            out.append((k.replace(":", "_"), *pts78[k]))
        else:
            raise SystemExit(f"不明な点: {k}（dirt_1・{'・'.join(T77_REFS)}・p000〜p299・t78:p000〜t78:p299・t76・t80）")
    return out


def resolve_model(m):
    """--model の名前（t76・t79）またはパス → npz のパス"""
    return MODELS.get(m, m)


def make_episode(key, c, phi, seed, tag="t80"):
    soil = dict(BASE_SOIL)
    soil.update(cohesion=float(c), friction_angle_deg=float(phi))
    cls = type(f"Demo_{tag}_{key}", (DemoEpisode,), {
        "name": f"ex_demo_{tag}_{key}",
        "description": f"【{tag.upper()}】推定の作業の後に戻りながら推論する（c={c / 1e3:.2f} kPa、φ={phi:.2f}°）",
        "SOIL_RANGES": {k: (v, v) for k, v in soil.items()},
        "POINT": key,
    })
    return cls(seed=seed)


# ---------------- 記録の行を控える ----------------
class _TapWriter:
    """Recorder の DictWriter を包み、書いた行から ROW_COLS の値を控える（記録の CSV と同じ値）"""

    def __init__(self, writer, rows):
        self.w, self.rows = writer, rows

    def writeheader(self):
        self.w.writeheader()

    def writerow(self, row):
        self.rows.append({c: row.get(c, math.nan) for c in ROW_COLS})
        self.w.writerow(row)


class TapRecorder(Recorder):
    """記録の動きは Recorder と同じ。書いた行を self.tap に控える"""

    def start(self, *a, **k):
        self.tap = []
        super().start(*a, **k)

    @property
    def writer(self):
        return self._writer

    @writer.setter
    def writer(self, w):
        self._writer = None if w is None else _TapWriter(w, self.tap)

    def tap_columns(self):
        with self.lock:
            rows = list(self.tap)
        return {c: np.array([r[c] for r in rows], dtype=object if c == "phase" else float) for c in ROW_COLS}


class DemoRunner(EpisodeRunner):
    def __init__(self, iface, on_phase):
        super().__init__(iface)
        iface.blade_listeners.remove(self.recorder._on_blade)   # 既定の Recorder を TapRecorder に替える
        self.recorder = TapRecorder(iface)
        self.recorder.row_sources.append(lambda: self.grid_probe.latest)   # T83b8 段1
        self.on_phase = on_phase

    def _phase(self, phase):
        self.on_phase(phase, "before")
        super()._phase(phase)
        self.on_phase(phase, "after")


# ---------------- 本体 ----------------
def main():
    ap = argparse.ArgumentParser(description="推定の作業の後、戻りながら (i) で (c, φ) を推論する（T76）")
    ap.add_argument("--points", nargs="+", default=["t80"],
                    help="dirt_1・c2f30 など T77 の基準点・p000〜p299（T66）・t78:p000〜（T78）、または t76・t80（既定）")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="t79（既定）・t76、または npz のパス")
    ap.add_argument("--tag", default="t80", help="エピソード名 ex_demo_<tag>_<土> の作業名")
    ap.add_argument("--seed", type=int, default=760)
    ap.add_argument("--out", default="", help="既定は data/agx242/pinn/<tag>/demo")
    ap.add_argument("--run-name", default="")
    ap.add_argument("--off", action="store_true", help="/estimation/state に off を送ってパネルを消し、終わる")
    a = ap.parse_args()

    # T83a4：Ctrl-C・SIGTERM でも停止の指令を送ってから終わる（ros/shutdown.py）
    init_without_signal_handlers()
    from ..ros.sim_interface import SimInterface
    iface = SimInterface()
    pub_state = iface.create_publisher(String, TOPIC_STATE, 10)
    pub_soil = iface.create_publisher(Float32MultiArray, TOPIC_SOIL, 10)
    ex = MultiThreadedExecutor()
    ex.add_node(iface)
    threading.Thread(target=ex.spin, daemon=True).start()
    log = iface.get_logger()

    def send_state(s):
        pub_state.publish(String(data=s))
        log.info(f"/estimation/state ← {s}（t = {iface.now():.2f} s）")

    if a.off:
        try:
            iface.wait_ready()
            deadline = time.monotonic() + 5.0
            while pub_state.get_subscription_count() == 0 and time.monotonic() < deadline:
                time.sleep(0.1)
            for _ in range(3):
                send_state("off")
                time.sleep(0.2)
        finally:
            close(iface, ex, stop=False)   # パネルを消すだけで機体は動かさないので、停止の指令は送らない
        return

    a.model_path = resolve_model(a.model)
    a.out = a.out or os.path.join(C.OUT_DIR, "pinn", a.tag, "demo")
    est = Estimator(a.model_path)
    points = demo_points(a.points)
    c_rng, phi_rng = (0.0, est.c_scale), (est.phi0, est.phi0 + est.phi_scale)
    log.info(f"モデル: {a.model_path}（出力の範囲 c {c_rng[0]:g}〜{c_rng[1]:g} Pa・φ {phi_rng[0]:g}〜{phi_rng[1]:g}°）")
    for key, c, phi in points:
        if not (c_rng[0] <= c <= c_rng[1] and phi_rng[0] <= phi <= phi_rng[1]):
            log.warn(f"{key} の真値（c {c:g} Pa・φ {phi:g}°）がモデルの出力の範囲の外です")
    rng = np.random.default_rng(a.seed)
    run_name = datetime.now().strftime("run_%Y%m%d_%H%M%S") + (f"_{a.run_name}" if a.run_name else "")
    run_dir = os.path.join(a.out, run_name)
    os.makedirs(run_dir, exist_ok=True)
    iface.run_name = run_name   # R3：setup の指令に入れ、check_watchdog.py が (run, request_id) で引く
    json.dump({"args": vars(a), "points": points, "config": {k: getattr(C, k) for k in dir(C) if k.isupper()},
               "return": dict(speed=RETURN_SPEED, min_speed=RETURN_MIN_SPEED, tol=RETURN_TOL, timeout=RETURN_TIMEOUT)},
              open(os.path.join(run_dir, "config.json"), "w"), indent=2, ensure_ascii=False)

    times = {}

    def on_phase(phase, when):
        if phase == "reloading" and when == "before":
            send_state("maneuver")                   # 前の回の推定値を作業の前に消す（Unity は maneuver で「—」に戻す）
        elif phase == "lowering" and when == "after":
            send_state("maneuver")                   # 読み込み直した後のシーンにも送る
            times["t_maneuver"] = iface.now()
        elif phase == "raising" and when == "after":
            times["t_raise"] = iface.now()
            send_state("estimating")

    runner = DemoRunner(iface, on_phase)
    try:
        iface.wait_ready()
        deadline = time.monotonic() + 5.0
        while pub_state.get_subscription_count() == 0 and time.monotonic() < deadline:
            time.sleep(0.1)
        if pub_state.get_subscription_count() == 0:
            log.warn(f"{TOPIC_STATE} の購読者（Unity の AutonomousControlOverlay）が見つかりません。表示されない見込み")
        for i, (key, c, phi) in enumerate(points):
            times.clear()
            ep = make_episode(key, c, phi, int(rng.integers(0, 2**31 - 1)), a.tag)
            fname = f"ep{i:04d}_{ep.name}.csv"
            log.info(f"[{i + 1}/{len(points)}] {ep.name}：c = {c:g} Pa、φ = {phi:g}°")
            rec = {"index": i, "point": key, "file": fname, "c_true_Pa": c, "phi_true_deg": phi, **ep.metadata()}
            n_ids = len(iface.setup_ids)
            try:
                summary = runner.run(ep, i, len(points), csv_path=os.path.join(run_dir, fname))
                rec.update(summary)
                rec.update(run_return(iface, runner, est, pub_soil, send_state, log))
                rec["status"] = "ok"
            except Exception as e:   # 1 本の失敗で全体を止めない
                log.error(f"失敗: {e}")
                iface.stop_all()
                rec["status"] = f"error: {e}"
            rec.update(times)
            rec["request_ids"] = iface.setup_ids[n_ids:]   # R3：check_watchdog.py が (run, request_id) で引く
            with open(os.path.join(run_dir, "demo.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(to_jsonable(rec), ensure_ascii=False) + "\n")
    finally:
        close(iface, ex, phase="finished")
    print(f"保存先: {run_dir}")


def run_return(iface, runner, est, pub_soil, send_state, log):
    """刃を上げたまま後退で開始位置へ戻る。戻り始めたら推論して /estimation/soil に送る"""
    rec_ = runner.recorder
    x0, y0, h0 = rec_.x0, rec_.y0, rec_.ground_h0
    out = {}
    # 作業の向き：開始位置 → 戻り始めの位置。着いたかは、この向きに沿った位置（横のずれを含まない）で判定する
    # （開始位置からの直線距離で判定すると、横に 0.2 m 以上ずれたときに止まらず下がり続ける）
    p = iface.pose
    L = math.hypot(p["x"] - x0, p["y"] - y0)
    ux, uy = (p["x"] - x0) / L, (p["y"] - y0) / L

    def along():
        p = iface.pose
        return (p["x"] - x0) * ux + (p["y"] - y0) * uy

    def lateral():
        p = iface.pose
        return -(p["x"] - x0) * uy + (p["y"] - y0) * ux

    def dist():
        return along()

    t0 = iface.now()
    out["t_return_start"] = t0
    out["return_start_distance"] = dist()
    iface.send_vel(-RETURN_SPEED)
    # 推論（記録の CSV に書いた行と同じ値から作る）
    w0 = time.perf_counter()
    x, info = build_features(rec_.tap_columns())
    per_seed = est.predict_seeds(x[None, :])[:, 0, :]
    c_hat, phi_hat = per_seed.mean(0)
    out["inference_wall_ms"] = (time.perf_counter() - w0) * 1e3
    if np.isnan(x).any():
        log.warn(f"入力に NaN が {int(np.isnan(x).sum())} 個あります（推定値を送りません）")
        out["inference_ok"] = False
    else:
        pub_soil.publish(Float32MultiArray(data=[float(c_hat), float(phi_hat)]))
        out["inference_ok"] = True
        log.info(f"/estimation/soil ← c = {c_hat:.0f} Pa、φ = {phi_hat:.2f}°")
    out["t_inference"] = iface.now()
    out.update(c_hat_Pa=float(c_hat), phi_hat_deg=float(phi_hat), c_hat_seeds_Pa=per_seed[:, 0].tolist(),
               phi_hat_seeds_deg=per_seed[:, 1].tolist(), x_live=x.tolist(), seq_count=info["seq_count"].tolist(),
               input_names=list(INPUT_NAMES))
    # 後退
    trace, t_tr = [], -math.inf
    while True:
        d = dist()
        if iface.now() - t_tr >= 0.5:
            t_tr = iface.now()
            pp = iface.pose
            trace.append([round(t_tr, 3), round(d, 4), round(lateral(), 4), round(math.degrees(pp["yaw"]), 3), round(pp["v_forward"], 4)])
        if d <= RETURN_TOL:
            break
        if iface.now() - t0 > RETURN_TIMEOUT:
            log.warn(f"{RETURN_TIMEOUT} s で開始位置に戻れませんでした（残り {d:.2f} m）")
            out["return_timeout"] = True
            break
        iface.send_vel(-max(RETURN_MIN_SPEED, min(RETURN_SPEED, d)))
        runner._lift_control(h0 + C.RAISE_HEIGHT)
        runner._sleep(stop_on_depth=False)
    iface.stop_all()
    out["t_arrive"] = iface.now()
    out["arrive_distance"] = dist()
    out["arrive_lateral"] = lateral()
    out["arrive_euclid"] = math.hypot(iface.pose["x"] - x0, iface.pose["y"] - y0)
    out["return_trace"] = trace   # [t, 作業の向きの位置, 横のずれ, yaw [deg], v_forward]
    send_state("realtime")
    return out


if __name__ == "__main__":
    main()
