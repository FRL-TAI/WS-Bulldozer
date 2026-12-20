"""
T66：PINN の学習データのデータセットを組む（data/pinn/t66/dataset.npz・DATASET.md・noise_floor.json）。

置き場所: analysis/pinn/build_dataset.py
使い方（コンテナ内、ワークスペース直下。先に check_t66.py data/pinn/t66/prod を回しておく）:
  python3 analysis/pinn/build_dataset.py [--src data/pinn/t66/prod] [--out data/pinn/t66]
  T78：python3 analysis/pinn/build_dataset.py --set t78 --src data/pinn/t78/prod（check_t66.py data/pinn/t78/prod の後）

決定：notes の decisions/2026-12-13_PINNの学習データの設計.md
1 本ごとに：
  - 行：check_t60.select_rows と同じ（走行中・走り出しから 1.5 s 後、かつ刃先の深さが目標の ±1 cm に初めて入った時刻から。docs/design.md §2）。
  - 区切り：distance（開始位置からの走行距離）を 0.625 m で 13 区切り（0〜8.125 m）。各区切りで SEQ_COLS を平均する。
    走り出しの除外で行がない区切り（ふつうは区切り 0・1 の一部）は NaN にし、seq_count に行数を書く。
  - 地形3成分：vis_net_pos・vis_net_neg・pile_volume_vis_wide の、最後の区切り（7.5〜8.125 m）の平均。
    T83b8 段2 からの記録では、この 3 列は bull_ope が /sim/terrain_truth の格子から作った値（列名は同じ。config.json の
    TERRAIN3_SOURCE が "terrain_truth"）。それより前の記録（2.37・T78 など）は Unity の soil_truth の値なので、混ぜない。
    --fee の pile_volume_vis は T83b8 段2 からの記録にはない（2.37 の記録でだけ使える）。
1 つの点に使える記録が 2 本以上あるときは、いちばん早い記録を使う。check_t66 の判定が NG の記録は使わない（点を除く）。

T67（--fee）：FEE に渡す幾何量の列を足した data/pinn/t67/dataset_fee.npz を作る（data/pinn/t66/ の中身は変えない）。
  python3 analysis/pinn/build_dataset.py --fee [--src data/pinn/t66/prod] [--base data/pinn/t66] [--out data/pinn/t67]
  - dataset.npz の配列をそのまま写し、fee_seq (N, 13, 3)・fee_cols・fee_nan_rows を足す。列は FEE_COLS（区切りの平均。行の選び方と区切りは上と同じ）。
  - dataset.npz と同じ記録・同じ行から作ったことを、seq を作り直して突き合わせて確かめる。
  決定：notes の decisions/2026-12-13_PINNの損失の形と第一版の比較.md
"""
import argparse
import csv
import json
import math
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(WS, "analysis", "design"))
import check_t60 as t60                      # noqa: E402

BIN = 0.625
N_BIN = 13
L_TASK = BIN * N_BIN
R_SPROCKET = 0.352
# 名前 → (列を作る関数, 単位, 入力に使うか, 雑音の下限（区切りの平均の標準偏差）, 下限の根拠)
SEQ = {
    "lift": (lambda r: r["lift_joint_effort"] / 1e3, "kN", True, 0.3, "T55：シリンダ圧の圧力計 0.5%FS 相当【推】"),
    "tilt": (lambda r: r["tilt_joint_effort"] / 1e3, "kN", True, 0.3, "T55：同上【推】"),
    "drive": (lambda r: (r["right_track_effort"] + r["left_track_effort"]) / R_SPROCKET / 1e3, "kN", True, 0.5,
              "T55：走行モータの差圧から求める駆動力【推】"),
    "depth": (lambda r: r["depth"], "m", True, 0.01,
              "T55 の表にない。機体の高さ（RTK-GNSS 約 1 cm）と同じ 0.01 m を仮に置く【推】"),
    "speed": (lambda r: r["v_forward"], "m/s", True, 0.005, "T55：対地速度 5 mm/s【推】"),
    "Fx": (lambda r: -r["F_total_x"] / 1e3, "kN", False, None, "実機では測れない（入力に使わない。物理の項との比較用）"),
    "Fz": (lambda r: -r["F_total_z"] / 1e3, "kN", False, None, "同上"),
}
SEQ_COLS = list(SEQ)
TERR = {
    "vis_net_pos": ("m³", 0.01, "T55：1 cm × 面積"),
    "vis_net_neg": ("m³", 0.01, "T55：同上"),
    "pile_volume_vis_wide": ("m³", 0.005, "T55：5 L"),
}
TERR_COLS = list(TERR)
# T67：FEE に渡す幾何量（入力には使わない。FEE の項と比べるため）
FEE_COLS = {
    "pile_volume_vis": "m³",     # 排土板の上端〜刃先の前 2 m・±1.48 m、粒子を含む高さ場から求めた山の体積
    "blade_alpha_deg": "deg",    # 排土板の角度（後ろ向きの水平からの角度。FEE の α = 180° − これ）
    "blade_width": "m",          # 排土板の幅
}


def one(path, fee=False):
    df = pd.read_csv(path)
    rows, ndrop, t_in = t60.select_rows(df, 0.12)
    seq = np.full((N_BIN, len(SEQ_COLS)), np.nan)
    cnt = np.zeros(N_BIN, int)
    terr = np.full(len(TERR_COLS), np.nan)
    if rows is None or not len(rows):
        return seq, cnt, terr, ndrop, t_in
    rows = rows[rows["distance"] < L_TASK]
    k = np.floor(rows["distance"] / BIN).astype(int)
    for j, c in enumerate(SEQ_COLS):
        m = SEQ[c][0](rows).groupby(k).mean()
        for b, v in m.items():
            seq[b, j] = v
    for b, n in k.value_counts().items():
        cnt[b] = n
    last = rows[k == N_BIN - 1]
    if len(last):
        terr = np.array([last[c].mean() for c in TERR_COLS], float)
    if fee:
        fs = np.full((N_BIN, len(FEE_COLS)), np.nan)
        for j, c in enumerate(FEE_COLS):
            m = rows[c].groupby(k).mean()        # 行の NaN は除いて平均する（行の NaN の数は別に返す）
            for b, v in m.items():
                fs[b, j] = v
        nan_rows = np.array([int(rows[c].isna().sum()) for c in FEE_COLS])
        return seq, cnt, terr, ndrop, t_in, fs, nan_rows
    return seq, cnt, terr, ndrop, t_in


def main_fee(a):
    """T67：dataset.npz に FEE の列を足した dataset_fee.npz を作る"""
    src, base, out = (os.path.join(WS, x) for x in (a.src, a.base, a.out))
    os.makedirs(out, exist_ok=True)
    ds = dict(np.load(os.path.join(base, "dataset.npz")))
    used = {u["episode_name"]: u["file"] for u in json.load(open(os.path.join(base, "dataset_sources.json"), encoding="utf-8"))["used"]}
    FS, NR, mism = [], [], []
    for i, name in enumerate(ds["episode_name"]):
        seq, cnt, terr, _, _, fs, nr = one(os.path.join(src, used[str(name)]), fee=True)
        same = (np.array_equal(cnt, ds["seq_count"][i]) and np.allclose(seq, ds["seq"][i], equal_nan=True)
                and np.allclose(terr, ds["terr"][i], equal_nan=True))
        if not same:
            mism.append(str(name))
        FS.append(fs), NR.append(nr)
    FS, NR = np.array(FS), np.array(NR)
    np.savez_compressed(os.path.join(out, "dataset_fee.npz"), **ds,
                        fee_seq=FS, fee_cols=np.array(list(FEE_COLS)), fee_units=np.array(list(FEE_COLS.values())),
                        fee_nan_rows=NR)
    b = slice(1, N_BIN)                         # 推定器と FEE に使う区切り 1〜12
    nan_bins = np.isnan(FS[:, b, :])
    print(f"dataset_fee.npz：N = {len(FS)}、seq・seq_count・terr が dataset.npz と食い違う記録 {len(mism)} 本 {mism[:5]}")
    for j, c in enumerate(FEE_COLS):
        v = FS[:, b, j]
        print(f"  {c}：区切り 1〜12 の NaN の区切り {int(nan_bins[:, :, j].sum())}（記録 {int(nan_bins[:, :, j].any(1).sum())} 本）、"
              f"行の NaN（使う行）の合計 {int(NR[:, j].sum())}、値 {np.nanmin(v):.4g}〜{np.nanmax(v):.4g}、中央値 {np.nanmedian(v):.4g}")
    return 1 if (nan_bins.any() or mism) else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="data/pinn/t66/prod")
    ap.add_argument("--out", default=None, help="既定：data/pinn/t66（--fee のときは data/pinn/t67）")
    ap.add_argument("--fee", action="store_true", help="T67：FEE の列を足した dataset_fee.npz を作る")
    ap.add_argument("--base", default="data/pinn/t66", help="--fee のとき：元の dataset.npz のあるところ")
    ap.add_argument("--set", default="t66", help="点の組（T78 は t78。DATASET.md の範囲・seed の文面に使う）")
    a = ap.parse_args()
    if a.fee:
        a.out = a.out or "data/pinn/t67"
        sys.exit(main_fee(a))
    a.out = a.out or f"data/pinn/{a.set}"
    from bull_ope.episodes.sandbox import ex_pinn as P
    SI = P.SETS[a.set]
    src, out = os.path.join(WS, a.src), os.path.join(WS, a.out)
    points = list(csv.DictReader(open(os.path.join(out, "points.csv"))))
    checks = json.load(open(os.path.join(src, "check_t66.json"), encoding="utf-8"))
    by_name = {}
    for x in sorted(checks, key=lambda x: (x["run"], x["file"] or "")):
        by_name.setdefault(x["episode_name"], []).append(x)

    names, used, dropped = [], [], []
    S, CNT, T, Y, SPLIT, META = [], [], [], [], [], []
    for p in points:
        cand = [x for x in by_name.get(p["episode_name"], []) if x["verdict"] != "NG"]
        if not cand:
            dropped.append(dict(episode_name=p["episode_name"], c=float(p["c_Pa"]), phi=float(p["phi_deg"]), split=p["split"],
                                reason="；".join(f"{x['run']}/{x['file']}：{x['verdict']}" for x in by_name.get(p["episode_name"], []))
                                or "記録なし"))
            continue
        x = cand[0]
        seq, cnt, terr, ndrop, t_in = one(os.path.join(src, x["run"], x["file"]))
        names.append(p["episode_name"])
        S.append(seq), CNT.append(cnt), T.append(terr)
        Y.append([float(p["c_Pa"]), float(p["phi_deg"])])
        SPLIT.append(p["split"])
        META.append([x["seed"], x.get("dev95", math.nan), x.get("stall", math.nan), 1.0 if x["verdict"] == "WARN" else 0.0,
                     t_in, float(x.get("dev95", 0) or 0) > 0.04])
        used.append(dict(episode_name=p["episode_name"], file=f"{x['run']}/{x['file']}", verdict=x["verdict"]))

    S, CNT, T, Y = np.array(S), np.array(CNT), np.array(T), np.array(Y)
    META = np.array(META, float)
    np.savez_compressed(
        os.path.join(out, "dataset.npz"),
        episode_name=np.array(names), split=np.array(SPLIT),
        y=Y, y_cols=np.array(["c_Pa", "phi_deg"]),
        seq=S, seq_count=CNT, seq_cols=np.array(SEQ_COLS), seq_input=np.array([SEQ[c][2] for c in SEQ_COLS]),
        bin_edges=np.arange(N_BIN + 1) * BIN,
        terr=T, terr_cols=np.array(TERR_COLS),
        seed=META[:, 0].astype(np.int64), dev95=META[:, 1], stall_frac=META[:, 2], check_warn=META[:, 3].astype(bool),
        t_in=META[:, 4], dev_over_4cm=META[:, 5].astype(bool),
    )
    floor = {"seq": {c: {"unit": SEQ[c][1], "floor": SEQ[c][3], "basis": SEQ[c][4]} for c in SEQ_COLS if SEQ[c][2]},
             "terr": {c: {"unit": TERR[c][0], "floor": TERR[c][1], "basis": TERR[c][2]} for c in TERR_COLS},
             "note": "区切り（0.625 m）の平均の標準偏差としての下限。学習のときに入力へ独立な正規の雑音として足す想定"
                     "（decisions/2026-12-13_PINNの学習データの設計.md）。根拠は notes の reports/2026-12-12_cとρを分ける案のためのAGXと今の仕組みの調査.md の表。"}
    json.dump(floor, open(os.path.join(out, "noise_floor.json"), "w"), ensure_ascii=False, indent=1)
    json.dump({"used": used, "dropped": dropped}, open(os.path.join(out, "dataset_sources.json"), "w"), ensure_ascii=False, indent=1)

    nb = {s: SPLIT.count(s) for s in ("train", "val", "test")}
    allbins = [b for b in range(N_BIN) if (CNT[:, b] > 0).all()] if len(CNT) else []
    md = f"""# {a.set.upper()} の PINN の学習データ（dataset.npz）

作成：{datetime.now():%Y-%m-%d %H:%M}（`analysis/pinn/build_dataset.py`、元の記録 `{a.src}`）
決定：notes の decisions/2026-12-13_PINNの学習データの設計.md

## 作業と土質
- 確定した推定の作業：地山の切削、深さ 12 cm、0.5 m/s、L = 8.125 m（エピソード `ex_pinn_{a.set}_*`、記録は 8.5 m まで）。
- (c, φ)：Sobol 列（scramble、seed {SI['sobol_seed']}）の最初の 300 点。c {SI['c'][0] / 1e3:g}〜{SI['c'][1] / 1e3:g} kPa、φ {SI['phi'][0]:g}〜{SI['phi'][1]:g}°。ρ 1,474 kg/m³・s 1.28・K = 1 は固定。
- 点の一覧と分け方：`points.csv`（分け方はエピソード単位の乱数、seed {SI['split_seed']}、学習 240・検証 30・テスト 30）。

## 本数
- 使った記録 {len(names)} 本（学習 {nb['train']}・検証 {nb['val']}・テスト {nb['test']}）。除いた点 {len(dropped)} 本（`dataset_sources.json` の dropped）。
- 深さのずれの 95% 点（8.125 m まで）が 4 cm を超えた記録：{int(META[:, 5].sum()) if len(META) else 0} 本（除かずに `dev_over_4cm` で印を付けた）。

## 配列（N = {len(names)}）
| キー | 形 | 中身 |
|---|---|---|
| `episode_name` | (N,) | エピソード名（`points.csv` の episode_name） |
| `split` | (N,) | "train" / "val" / "test" |
| `y` | (N, 2) | 正解：c [Pa]、φ [deg]（`y_cols`） |
| `seq` | (N, 13, {len(SEQ_COLS)}) | 区切り（0.625 m）ごとの平均。列は `seq_cols`（下の表） |
| `seq_count` | (N, 13) | 区切りの行数（50 Hz）。0 の区切りは `seq` が NaN |
| `seq_input` | ({len(SEQ_COLS)},) | その列を推定器の入力に使うか（−F_x・−F_z は False） |
| `bin_edges` | (14,) | 区切りの境目 [m]（開始位置からの走行距離 distance） |
| `terr` | (N, 3) | 地形3成分（組A）の最後の区切り（7.5〜8.125 m）の平均 [m³]（`terr_cols`） |
| `seed` | (N,) | collect_data が付けたエピソードの seed（土質・操作には使っていない） |
| `dev95` | (N,) | 深さのずれ（depth − target の絶対値）の 95% 点 [m]（使う行、8.125 m まで） |
| `dev_over_4cm` | (N,) | dev95 > 0.04 m |
| `stall_frac` | (N,) | 失速の行の割合（前進の指令がある行のうち v_forward < 0.2 × 指令） |
| `check_warn` | (N,) | check_recording の判定が WARN（NG の記録は入れていない） |
| `t_in` | (N,) | 走り出しから刃先の深さが目標の ±1 cm に入るまでの時間 [s] |

## 列
| 列 | 単位 | 入力に使うか | 中身 |
|---|---|---|---|
""" + "\n".join(f"| `{c}` | {SEQ[c][1]} | {'使う' if SEQ[c][2] else '使わない'} | {d} |" for c, d in [
        ("lift", "リフトの関節の力 `lift_joint_effort`"), ("tilt", "チルトの関節の力 `tilt_joint_effort`"),
        ("drive", "走行の駆動力（左右の履帯のトルクの和 ÷ 起動輪の半径 0.352 m）"), ("depth", "刃先の深さ（実際の値）`depth`"),
        ("speed", "対地速度 `v_forward`"), ("Fx", "−F_x（排土板にかかる力の前後成分）。実機では測れない"),
        ("Fz", "−F_z（同 上下成分）。実機では測れない")]) + "\n" + "\n".join(
        f"| `{c}`（terr） | m³ | 使う | 地形3成分（組A） |" for c in TERR_COLS) + f"""

## 行の選び方と区切り
- 行：走行中（phase = running）で、走り出しから 1.5 s たち、かつ刃先の深さが目標の ±1 cm に初めて入った時刻からの行（`analysis/design/check_t60.py` の select_rows、docs/design.md §2 と同じ）。
- 区切り：distance を 0.625 m で切った 13 区切り（0〜8.125 m）。走り出しの除外で、最初の区切りには行がないことがある（`seq_count` が 0、`seq` が NaN）。全記録で行がある区切り：{allbins[0] if allbins else '—'}〜{allbins[-1] if allbins else '—'}。
- 推定器の入力は区切り 1〜12（12 区切り）とし、区切り 0 は使わない（notes の decisions/2026-12-13_T66の未解決の扱い.md の2）。`seq` は 13 区切りのまま作り直さず、区切り 0 は読み込みのときに落とす。
- 地形3成分は、最後の区切りの平均（解析の「L で終わる区切りの平均」と同じ）。

## 雑音
- 区切りの Σ は作り込まない。学習のときに `noise_floor.json` の下限（区切りの平均の標準偏差）で入力に雑音を足す。
- `depth` の下限は T55 の表になく、0.01 m を置いた【推】。0.01 m で確定した：実機では刃先の深さをリフトのストロークと機体の位置・姿勢（GNSS）から求めるので 1 cm 程度とみる。T55 の表にない値なので【推】は残す（notes の decisions/2026-12-13_T66の未解決の扱い.md の1）。

## 使わないもの
- 高さのグリッド（`*_heightgrid.csv`）は記録したが入れていない。締固めは記録していない。
"""
    open(os.path.join(out, "DATASET.md"), "w").write(md)
    print(md)
    if dropped:
        print("除いた点：", dropped)


if __name__ == "__main__":
    main()
