"""T56 の試しの記録の点検：案ごとに、走行時間・距離・深さのずれ・失速・slip_ratio・格子の回数を出す。
使い方：python3 analysis/screening/smoke_t56.py <run フォルダ>...
深さのずれ：settled_cut_rows(allow_nonpositive=True) の行で depth − target_depth（正 = 目標より下）の 95% 点。
失速：running の行のうち、指令が前進（cmd_vx > 0.05）なのに対地速度が指令の 2 割未満の割合。
"""
import json, os, sys
import numpy as np
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "validation"))
from check_physics import settled_cut_rows  # noqa: E402

for run in sys.argv[1:]:
    for line in open(os.path.join(run, "episodes.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        if r.get("status") != "ok":
            print(r["episode_name"], r.get("status")); continue
        df = pd.read_csv(os.path.join(run, r["file"]))
        rows = settled_cut_rows(df, allow_nonpositive=True)
        dev = (rows["depth"] - rows["target_depth"]).to_numpy()
        run_ = df[df["phase"] == "running"]
        fwd = run_[run_["cmd_vx"] > 0.05]
        stall = float(np.mean(fwd["speed"] < 0.2 * fwd["cmd_vx"])) if len(fwd) else float("nan")
        sl = run_["slip_ratio"] if "slip_ratio" in run_ else pd.Series(dtype=float)
        print(f"{r['episode_name']:24s} t={r['run_time']:5.1f} d={r['run_distance']:5.2f} "
              f"dev95={np.percentile(dev, 95)*100:5.1f}cm devmin={dev.min()*100:5.1f}cm stall={stall:.3f} "
              f"slip(n={sl.notna().sum()}, med={sl.median():.3f}) grid={r.get('heightgrid_snapshots')} final={r.get('heightgrid_final')} "
              f"min_v={run_['v_forward'].min():.3f}")
