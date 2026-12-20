"""学習用データを収集する。

例：
  ros2 run bull_ope collect_data --list
  ros2 run bull_ope collect_data --episodes dataset_flat_cut dataset_flat_piecewise --num 20 --sampling lhs
  ros2 run bull_ope collect_data --episodes all --num 5 --run-name pilot

出力（<OUT_DIR>/<実行名>/。OUT_DIR の既定は <DATA_DIR>/agx242）：
  config.json      実行時の設定
  episodes.jsonl   エピソードごとの条件・土質・結果（1エピソード終わるごとに追記）
  episodes.csv     同じ内容の表（全エピソード終了時に作成）
  ep0000_<名前>.csv  1行 = 1時刻（50 Hz）の時系列データ

Unity とのつながりの時間切れ（ConnectionTimeout：読み込み直し・setup の応答・トピックの受信・シミュレーション時刻の停止）と、
setup の後のシーンの読み込み直し（SceneReloaded：boot_id の変化。Unity の RosConnectionWatchdog の 2 段目など）では、
すぐには止めない（E3。notes decisions/2026-12-21_Endpointとrequest_idの直し方.md）。/sim/episode_status がまた届く
（つなぎ直しが済む）のを見て、届いたらすぐにそのエピソードを 1 回だけやり直す。C.RESUME_TIMEOUT [s] たっても届かなければ、
今までどおり失敗として数える。やり直した回数（retries）と届くまでの時間（resume_wait_s）を episodes.jsonl に書く。

setup の指令に実行の名前（出力のフォルダ名）を入れる。Unity は Editor.log の setup の行に run=<名前> を書き、
check_watchdog.py は (run, request_id) でエピソードと突き合わせる（R3）。
"""
import argparse
import csv
import json
import os
import signal
import sys
import threading
import time
import traceback
from dataclasses import asdict
from datetime import datetime

import numpy as np
import rclpy
from rclpy.executors import MultiThreadedExecutor
from rclpy.signals import SignalHandlerOptions

from .. import config as C
from ..core.runner import EpisodeRunner, SkipEpisode
from ..episodes import SoilParams, available_episodes
from ..recording.json_utils import to_jsonable


def lhs_soils(cls, n, rng):
    """ラテン超方格法で土質パラメータを n 組つくる（範囲は cls.SOIL_RANGES）"""
    cols = {}
    for key, (lo, hi) in cls.SOIL_RANGES.items():
        u = (rng.permutation(n) + rng.random(n)) / n
        cols[key] = lo + (hi - lo) * u
    return [SoilParams(**{k: float(v[i]) for k, v in cols.items()}) for i in range(n)]


def build_plan(names, num, seed, sampling):
    registry = available_episodes()
    if names == ["all"]:
        names = list(registry)
    unknown = [n for n in names if n not in registry]
    if unknown:
        raise SystemExit(f"不明なエピソード: {unknown}（--list で一覧を表示）")
    rng = np.random.default_rng(seed)
    plan = []
    for name in names:
        cls = registry[name]
        soils = lhs_soils(cls, num, rng) if sampling == "lhs" else [None] * num
        for soil in soils:
            plan.append(cls(seed=int(rng.integers(0, 2**31 - 1)), soil=soil))
    rng.shuffle(plan)   # 種類が偏らないよう順番を混ぜる
    return plan


def write_table(path, records):
    """エピソードの種類ごとに列が違うので、全列の和集合で表にする"""
    if not records:
        return
    keys = []
    for r in records:
        keys += [k for k in r if k not in keys]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, restval="")
        w.writeheader()
        w.writerows(records)



def send_stop(iface, repeat=3, interval=0.1):
    """停止の指令を repeat 回、実時間 interval [s] おきに送る（T83a3）。最後に送ってから interval だけ待つ。"""
    for _ in range(repeat):
        iface.stop_all()
        time.sleep(interval)

def main():
    ap = argparse.ArgumentParser(description="土質パラメータ推定用の学習データを収集する")
    ap.add_argument("--list", action="store_true", help="使えるエピソードの一覧を表示して終了")
    ap.add_argument("--episodes", nargs="+", default=["all"], help="実行するエピソード名（all で全種類）")
    ap.add_argument("--num", type=int, default=5, help="エピソードの種類ごとの実行回数")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--sampling", choices=["uniform", "lhs"], default="lhs", help="土質パラメータの決め方")
    ap.add_argument("--out", default=C.OUT_DIR)
    ap.add_argument("--run-name", default="")
    ap.add_argument("--max-consecutive-errors", type=int, default=3,
                    help="エラーがこの回数続いたら収集を止める（Unity が止まったときに時間を無駄にしないため）。0 で止めない")
    a = ap.parse_args()

    if a.list:
        for name, cls in available_episodes().items():
            flag = "（要 AGX_GRID_CONTROL）" if cls.REQUIRES_GRID_CONTROL else ""
            print(f"{name:20s} {cls.description}{flag}")
        return

    plan = build_plan(a.episodes, a.num, a.seed, a.sampling)
    run_name = datetime.now().strftime("run_%Y%m%d_%H%M%S") + (f"_{a.run_name}" if a.run_name else "")
    run_dir = os.path.join(a.out, run_name)
    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, "config.json"), "w") as f:
        cfg = {k: getattr(C, k) for k in dir(C) if k.isupper()}
        json.dump({"args": vars(a), "config": cfg, "num_episodes": len(plan)}, f, indent=2, ensure_ascii=False)

    # T83a3：rclpy の信号の処理を使わない。rclpy に任せると、Ctrl-C（SIGINT）で ROS の接続（context）が先に閉じられ、
    # 下の finally の停止の指令が送れない（"publisher's context is invalid"）。SIGTERM では接続が閉じられるだけで
    # プロセスが終わらない。どちらも KeyboardInterrupt にして finally を通し、停止の指令を送ってから終わる。
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)

    def _interrupt(signum, frame):
        raise KeyboardInterrupt(f"signal {signum}")
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _interrupt)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    from ..ros.sim_interface import ConnectionTimeout, SimInterface
    iface = SimInterface()
    iface.run_name = run_name
    ex = MultiThreadedExecutor()
    ex.add_node(iface)
    threading.Thread(target=ex.spin, daemon=True).start()
    runner = EpisodeRunner(iface)
    log = iface.get_logger()

    jsonl_path = os.path.join(run_dir, "episodes.jsonl")
    records = []
    consecutive_errors = 0
    aborted = False
    resumes = []   # (エピソードの番号, 届くまでの時間 [s] か None)
    try:
        iface.wait_ready()
        t_start = time.monotonic()
        for i, ep in enumerate(plan):
            fname = f"ep{i:04d}_{ep.name}.csv"
            row = {"episode_index": i, "file": fname, **ep.metadata()}
            log.info(f"[{i + 1}/{len(plan)}] {ep.name} seed={ep.seed} soil={asdict(ep.soil)}")
            row.update(retries=0, resume_wait_s=None)
            n_ids = len(iface.setup_ids)
            for attempt in (0, 1):   # E3：つながりの時間切れのときだけ、つなぎ直しを見て 1 回だけやり直す
                try:
                    summary = runner.run(ep, i, len(plan), csv_path=os.path.join(run_dir, fname))
                    row.update(summary, status="ok")
                    consecutive_errors = 0
                except SkipEpisode as e:
                    log.warn(f"スキップ: {e}")
                    row.update(status=f"skipped: {e}")
                except ConnectionTimeout as e:
                    if attempt == 0:
                        t_fail = time.monotonic()
                        log.warn(f"つながりの時間切れ（{type(e).__name__}）: {e}。/sim/episode_status がまた届くのを待ちます（上限 {C.RESUME_TIMEOUT:g} s）")
                        iface.stop_all()
                        waited = iface.wait_status_resumed(t_fail, C.RESUME_TIMEOUT)
                        resumes.append((i, waited))
                        if waited is not None:
                            log.warn(f"episode_status が {waited:.1f} s で届きました。このエピソードをやり直します")
                            row.update(retries=1, resume_wait_s=round(waited, 3))
                            continue
                        e = ConnectionTimeout(f"{e}（{C.RESUME_TIMEOUT:g} s たっても episode_status が届かない）")
                    log.error(f"失敗: {e}\n{traceback.format_exc()}")
                    row.update(status=f"error: {e}")
                    iface.stop_all()
                    consecutive_errors += 1
                except Exception as e:  # 1つの失敗で全体を止めない
                    log.error(f"失敗: {e}\n{traceback.format_exc()}")
                    row.update(status=f"error: {e}")
                    iface.stop_all()
                    consecutive_errors += 1
                break
            row["request_ids"] = iface.setup_ids[n_ids:]   # このエピソードで送った setup の番号（やり直しで 2 つになりうる）
            records.append(row)
            try:
                line = json.dumps(to_jsonable(row), ensure_ascii=False, allow_nan=False)
            except (TypeError, ValueError) as e:
                # 変換しきれなかった場合も、収集全体は止めずに最低限の情報だけ残す
                log.error(f"episodes.jsonl への記録に失敗: {e}")
                line = json.dumps({
                    "episode_index": row.get("episode_index"),
                    "episode_name": row.get("episode_name"),
                    "file": row.get("file"),
                    "status": f"record_error: {e}",
                }, ensure_ascii=False)
            with open(jsonl_path, "a", encoding="utf-8") as f:   # 途中で止まっても残るよう1件ずつ追記
                f.write(line + "\n")
            elapsed = time.monotonic() - t_start
            log.info(f"経過 {elapsed / 60:.1f} 分、残り約 {elapsed / (i + 1) * (len(plan) - i - 1) / 60:.1f} 分")
            if a.max_consecutive_errors and consecutive_errors >= a.max_consecutive_errors:
                log.error(f"エラーが {consecutive_errors} 回続いたので収集を止めます（Unity が止まっていないか確認してください）")
                aborted = True
                break
    finally:
        if resumes:
            ok = [w for _, w in resumes if w is not None]
            log.info(f"E3 のやり直し: {len(ok)} 回（届くまで {', '.join(f'{w:.1f}' for w in ok) or '-'} s）、"
                     f"届かなかった {len(resumes) - len(ok)} 回（エピソード {[i for i, _ in resumes]}）")
        else:
            log.info("E3 のやり直し: 0 回")
        # 止める順：停止の指令（走行の速度 0、排土板は速度 0 でその場に保つ）を何回か送り、ROS-TCP-Endpoint が Unity へ
        # 渡す時間を待ってから、executor・ノード・rclpy を閉じる（T83a3）。途中で失敗しても、残りの手順は続ける。
        for step in (lambda: write_table(os.path.join(run_dir, "episodes.csv"), records),
                     lambda: send_stop(iface),
                     lambda: iface.set_phase("finished"),
                     lambda: ex.shutdown(timeout_sec=1.0),
                     lambda: iface.destroy_node(),
                     lambda: rclpy.shutdown()):
            try:
                step()
            except Exception as e:
                print(f"終わりの処理で失敗: {e}", file=sys.stderr)
    print(f"保存先: {run_dir}")
    if aborted:
        sys.exit(2)


if __name__ == "__main__":
    main()
