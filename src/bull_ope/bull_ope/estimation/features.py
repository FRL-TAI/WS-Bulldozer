"""
記録の行から推定器 (i) の 63 入力を作る（T76）。ノード（実行中に集めた行）とオフライン（CSV）で共通。

定義は analysis/pinn/build_dataset.py（T66 の dataset.npz）と同じ：
  - 行：phase = running で、走り出し・目標深さの変化から SETTLE = 1.5 s たち、目標深さが正で、
    かつ刃先の深さが目標の ±1 cm に初めて入った時刻（running の行で判定）以降の行
    （analysis/validation/check_physics.settled_cut_rows ＋ analysis/design/check_t60.select_rows）。
    running の行が 100 行未満なら行なし。
  - 区切り：distance（開始位置からの走行距離）< 8.125 m の行を 0.625 m で 13 区切りにし、各区切りで平均する
    （pandas の groupby の mean と同じく NaN は除く）。
  - 入力：区切り 1〜12 × (lift, tilt, drive, depth, speed) の 60 個（区切りの順、その中で列の順）＋
    地形3成分（vis_net_pos, vis_net_neg, pile_volume_vis_wide）の最後の区切り（7.5〜8.125 m）の平均 = 63 個。
    lift・tilt は関節の力 [kN]、drive は左右の履帯のトルクの和 ÷ 0.352 m [kN]、depth [m]、speed は v_forward [m/s]。

地形3成分の出どころ：T83b8 段2 から、bull_ope が /sim/terrain_truth の格子から作った値（estimation/grid_terrain.py、
列名は同じ。config.json の TERRAIN3_SOURCE）。それより前の記録は Unity の soil_truth の値（暫定の置き換え。
(i) の入力は T84 の取り直しで吟味し直す。notes decisions/2026-12-20_debug_soil_truthをT83cの前に消しh0をterrain_truthから求める.md の 3）。

決定：notes の decisions/2026-12-15_推定の作業の後に戻りながら(i)で推論する.md
"""
import math

import numpy as np

BIN = 0.625
N_BIN = 13
L_TASK = BIN * N_BIN
SETTLE = 1.5
MIN_RUN_ROWS = 100
DEPTH_HIT = 0.01
R_SPROCKET = 0.352
BINS_IN = range(1, 13)
SEQ_IN = ("lift", "tilt", "drive", "depth", "speed")
TERR_COLS = ("vis_net_pos", "vis_net_neg", "pile_volume_vis_wide")
# 行から取る列（ノードが実行中に集める列。CSV の列名と同じ）
ROW_COLS = ("phase", "t", "target_depth", "depth", "distance", "v_forward",
            "lift_joint_effort", "tilt_joint_effort", "right_track_effort", "left_track_effort") + TERR_COLS
INPUT_NAMES = tuple(f"{c}_b{b}" for b in BINS_IN for c in SEQ_IN) + TERR_COLS


def _seq_values(r):
    """列の辞書（numpy の配列）→ (n, 5) の lift・tilt・drive・depth・speed"""
    return np.column_stack([
        r["lift_joint_effort"] / 1e3,
        r["tilt_joint_effort"] / 1e3,
        (r["right_track_effort"] + r["left_track_effort"]) / R_SPROCKET / 1e3,
        r["depth"],
        r["v_forward"],
    ])


def select_rows(cols):
    """cols：列名 → 配列（全行、記録の順）。使う行の真偽の配列（running の行の中）と running の行の添字を返す。
    使える行がなければ (None, None)"""
    phase = np.asarray(cols["phase"]).astype(str)
    run = np.where(phase == "running")[0]
    t = np.asarray(cols["t"], float)[run]
    tgt = np.asarray(cols["target_depth"], float)[run]
    if len(run) < MIN_RUN_ROWS or not (np.nanmax(tgt) > 0):
        return None, None
    keep = np.zeros(len(run), bool)
    lc = t[0]
    for i in range(len(run)):
        if i > 0 and abs(tgt[i] - tgt[i - 1]) > 1e-9:
            lc = t[i]
        keep[i] = t[i] - lc >= SETTLE and tgt[i] > 0
    depth = np.asarray(cols["depth"], float)[run]
    hit = np.where(np.abs(depth - tgt) < DEPTH_HIT)[0]
    t_in = t[hit[0]] if len(hit) else math.inf
    keep &= t >= t_in
    return keep, run


def build_features(cols):
    """cols：列名 → 配列（ROW_COLS を含む）。返り値 (x (63,), info)。作れない区切りがあれば x に NaN が入る"""
    seq = np.full((N_BIN, len(SEQ_IN)), np.nan)
    cnt = np.zeros(N_BIN, int)
    terr = np.full(len(TERR_COLS), np.nan)
    keep, run = select_rows(cols)
    if keep is not None:
        idx = run[keep]
        r = {c: np.asarray(cols[c], float)[idx] for c in ROW_COLS if c != "phase"}
        m = r["distance"] < L_TASK
        r = {c: v[m] for c, v in r.items()}
        k = np.floor(r["distance"] / BIN).astype(int)
        vals = _seq_values(r)
        for b in range(N_BIN):
            sel = k == b
            cnt[b] = int(sel.sum())
            if cnt[b]:
                for j in range(len(SEQ_IN)):
                    v = vals[sel, j]
                    v = v[~np.isnan(v)]
                    if len(v):
                        seq[b, j] = v.mean()
        last = k == N_BIN - 1
        if last.any():
            for j, c in enumerate(TERR_COLS):
                v = r[c][last]
                v = v[~np.isnan(v)]
                if len(v):
                    terr[j] = v.mean()
    x = np.concatenate([seq[1:13].reshape(-1), terr])
    return x, {"seq": seq, "seq_count": cnt, "terr": terr, "n_rows": int(cnt.sum())}


def features_from_csv(path):
    """記録の CSV（ep*_<名前>.csv）から入力を作る（オフライン用。pandas を使う）"""
    import pandas as pd
    df = pd.read_csv(path)
    return build_features({c: df[c].to_numpy() for c in ROW_COLS})
