#!/usr/bin/env python3
"""
地形の高さの格子の記録（<名前>_terrain.npz、T83b6）を点検する。

見ること：
  - 形：elevation が (N, rows, cols)、elevation_initial が (rows, cols)、x・y の長さ、rows・cols・resolution の整合
  - 時刻：sim_time が増え続けるか、間隔の中央値・最大（record_period との比）、最大の間隔が 3 × 中央値を超えたら WARN
  - NaN：elevation・elevation_initial の NaN の数（真値では出ない。1 つでもあれば NG）
  - elevation_initial：記録の間に変わった回数（initial_changed、0 でなければ WARN）
  - ep*.csv があれば、格子の時刻がエピソードの記録の範囲を覆っているか

使い方：
  python3 analysis/validation/check_terrain.py <run のフォルダ または *_terrain.npz> [...]
終了コード：NG が 1 つでもあれば 1
"""
import glob
import os
import sys

import numpy as np


def check(path):
    z = np.load(path)
    res = []   # (判定, 内容)
    e, e0 = z["elevation"], z["elevation_initial"]
    rows, cols = int(z["rows"]), int(z["cols"])
    t = z["sim_time"]
    shape_ok = (e.ndim == 3 and e.shape[1:] == (rows, cols) and e0.shape == (rows, cols)
                and len(z["x"]) == rows and len(z["y"]) == cols and len(t) == e.shape[0])
    lx_ok = abs(rows * float(z["resolution"]) - float(z["length_x"])) < 1e-6 and \
        abs(cols * float(z["resolution"]) - float(z["length_y"])) < 1e-6
    res.append(("OK" if shape_ok and lx_ok else "NG",
                f"形 elevation {e.shape}、elevation_initial {e0.shape}、マス {float(z['resolution'])} m、"
                f"frame {str(z['frame_id'])}、x {z['x'].min():.4f}〜{z['x'].max():.4f} m・y {z['y'].min():.4f}〜{z['y'].max():.4f} m"))
    dt = np.diff(t)
    if len(dt):
        med, mx = float(np.median(dt)), float(dt.max())
        mono = bool((dt > 0).all())
        level = "NG" if not mono else ("WARN" if mx > 3 * med else "OK")
        res.append((level, f"時刻 {len(t)} 個、{t[0]:.3f}〜{t[-1]:.3f} s、間隔の中央値 {med * 1000:.1f} ms・最大 {mx * 1000:.1f} ms"
                           f"（record_period {float(z['record_period']):g} s）{'' if mono else '、増えていない所がある'}"))
    n_nan, n0_nan = int(np.isnan(e).sum()), int(np.isnan(e0).sum())
    res.append(("OK" if n_nan == 0 and n0_nan == 0 else "NG", f"NaN elevation {n_nan}・elevation_initial {n0_nan}"))
    ch = int(z["initial_changed"])
    res.append(("OK" if ch == 0 else "WARN", f"elevation_initial が記録の間に変わった格子 {ch} 個"))
    csv = path.replace("_terrain.npz", ".csv")
    if os.path.exists(csv):
        import pandas as pd
        st = pd.read_csv(csv, usecols=["sim_time"])["sim_time"]
        cover = t[0] <= st.iloc[0] + 0.5 and t[-1] >= st.iloc[-1] - 0.5
        res.append(("OK" if cover else "WARN",
                    f"ep*.csv の sim_time {st.iloc[0]:.3f}〜{st.iloc[-1]:.3f} s を格子の時刻が覆う（±0.5 s）"))
    return res


def main(args):
    paths = []
    for a in args:
        paths += sorted(glob.glob(os.path.join(a, "*_terrain.npz"))) if os.path.isdir(a) else [a]
    if not paths:
        print("*_terrain.npz が見つかりません")
        return 1
    bad = 0
    for p in paths:
        print(f"== {p}")
        for level, msg in check(p):
            print(f"  [{level}] {msg}")
            bad += level == "NG"
    print(f"NG {bad} 件")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
