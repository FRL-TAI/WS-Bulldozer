"""
T78：新しい範囲の学習データ（data/pinn/t78/dataset.npz）を確かめ、T66 の記録のうち新しい範囲に入るものの一覧を書く。

置き場所: analysis/pinn/check_t78.py
使い方（コンテナ内、ワークスペース直下。先に check_t66.py data/pinn/t78/prod と build_dataset.py --set t78 を回しておく）:
  python3 analysis/pinn/check_t78.py [--report data/pinn/t78/check_t78.md]

確かめること：
  1. dataset.npz のキー・形（本数の軸を除く）・型・列名（seq_cols・terr_cols・y_cols・seq_input・bin_edges）が T66 と同じ。
  2. ラベル y が新しい範囲（c 0〜10 kPa・φ 25〜45°）の中にあり、points.csv と ex_pinn.points("t78")（Sobol 列）の値と一致する。
     分け方も ex_pinn.split("t78") と一致する。
  3. 使った記録の episodes.jsonl の土質（soil_cohesion・soil_friction_angle_deg）と、Unity が入れた値（label_c・label_phi）がその点の値と一致する
     （check_t66.py が check_recording に渡す土質と同じ値。記録の label 列との突き合わせは check_t66.py の項目）。
  4. T66 の dataset.npz のうち新しい範囲に入る記録の一覧を data/pinn/t78/t66_in_range.csv に書く（T79 の比較用。混ぜない）。
"""
import argparse
import csv
import json
import os

import numpy as np

from bull_ope.episodes.sandbox import ex_pinn as P

WS = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
COLS = ["seq_cols", "terr_cols", "y_cols", "seq_input", "bin_edges"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default=os.path.join(WS, "data/pinn/t78/check_t78.md"))
    a = ap.parse_args()
    d66, d78 = (os.path.join(WS, f"data/pinn/{s}") for s in ("t66", "t78"))
    A, B = np.load(os.path.join(d66, "dataset.npz")), np.load(os.path.join(d78, "dataset.npz"))
    L = ["# T78 の学習データの確かめ", ""]
    ok_all = True

    # 1. 形・列
    L += ["## 1. dataset.npz の形・列（T66 と比べる）", "", "| キー | T66 | T78 | 一致 |", "|---|---|---|---|"]
    same_keys = sorted(A.files) == sorted(B.files)
    for k in sorted(set(A.files) | set(B.files)):
        sa = (A[k].shape, str(A[k].dtype)) if k in A.files else None
        sb = (B[k].shape, str(B[k].dtype)) if k in B.files else None
        if k in COLS:
            eq = sa is not None and sb is not None and np.array_equal(A[k], B[k])
        else:
            eq = sa is not None and sb is not None and sa[0][1:] == sb[0][1:] and sa[1] == sb[1]
        ok_all &= eq
        L.append(f"| `{k}` | {sa} | {sb} | {'○' if eq else '×'} |")
    L += ["", f"キーの集合：{'一致' if same_keys else '不一致'}。列名・区切りの境目（{', '.join(COLS)}）は値まで比べ、ほかは本数の軸を除いた形と型を比べた。", ""]
    ok_all &= same_keys

    # 2. ラベル
    S = P.SETS["t78"]
    pts = {f"ex_pinn_t78_{k}": (c, phi) for k, c, phi in P.points("t78")}
    sp = P.split("t78")
    sp_name = {f"ex_pinn_t78_p{i:03d}": v for i, v in sp.items()}
    rows = {r["episode_name"]: r for r in csv.DictReader(open(os.path.join(d78, "points.csv")))}
    y, names, split = B["y"], [str(x) for x in B["episode_name"]], [str(x) for x in B["split"]]
    in_rng = ((y[:, 0] >= S["c"][0]) & (y[:, 0] <= S["c"][1]) & (y[:, 1] >= S["phi"][0]) & (y[:, 1] <= S["phi"][1]))
    d_sobol = np.array([[abs(y[i, 0] - pts[n][0]), abs(y[i, 1] - pts[n][1])] for i, n in enumerate(names)])
    d_csv = np.array([[abs(y[i, 0] - float(rows[n]["c_Pa"])), abs(y[i, 1] - float(rows[n]["phi_deg"]))] for i, n in enumerate(names)])
    sp_ok = all(split[i] == sp_name[n] == rows[n]["split"] for i, n in enumerate(names))
    cnt = {s: split.count(s) for s in ("train", "val", "test")}
    ok_all &= bool(in_rng.all()) and d_sobol.max() == 0 and d_csv.max() == 0 and sp_ok
    L += ["## 2. ラベル", "",
          f"- 本数 {len(names)}（{cnt}）。範囲の中：{int(in_rng.sum())}/{len(names)}。c {y[:, 0].min():.1f}〜{y[:, 0].max():.1f} Pa、φ {y[:, 1].min():.3f}〜{y[:, 1].max():.3f}°。",
          f"- Sobol 列（ex_pinn.points('t78')）との差の最大：c {d_sobol[:, 0].max():g} Pa、φ {d_sobol[:, 1].max():g}°。points.csv との差の最大：c {d_csv[:, 0].max():g}、φ {d_csv[:, 1].max():g}。",
          f"- 分け方（split）が ex_pinn.split('t78')・points.csv と一致：{'○' if sp_ok else '×'}", ""]

    # 3. 記録の土質
    used = {u["episode_name"]: u["file"] for u in json.load(open(os.path.join(d78, "dataset_sources.json"), encoding="utf-8"))["used"]}
    soil = {}
    for name, f in used.items():
        run = f.split("/")[0]
        for line in open(os.path.join(d78, "prod", run, "episodes.jsonl"), encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r["episode_name"] == name and r.get("file") == f.split("/", 1)[1]:
                    soil[name] = (r["soil_cohesion"], r["soil_friction_angle_deg"], r["soil_density"], r.get("soil_swell_factor"),
                                  r.get("label_c"), r.get("label_phi"))
    ds = np.array([[abs(soil[n][0] - pts[n][0]), abs(soil[n][1] - pts[n][1])] for n in names])
    rho = {soil[n][2] for n in names}
    sw = {soil[n][3] for n in names}
    dl = np.array([[abs(soil[n][4] - pts[n][0]), abs(soil[n][5] - pts[n][1])] for n in names])
    ok_all &= len(soil) == len(names) and ds.max() < 1e-6 and dl[:, 0].max() < 1e-3 and dl[:, 1].max() < 1e-4
    L += ["## 3. 記録の土質（episodes.jsonl）", "",
          f"- 見つかった記録 {len(soil)}/{len(names)}。点の値との差の最大：c {ds[:, 0].max():g} Pa、φ {ds[:, 1].max():g}°。ρ {sorted(rho)}、s {sorted(sw, key=str)}。",
          f"- Unity が入れた値（label_c・label_phi）と点の値の差の最大：c {dl[:, 0].max():.3g} Pa、φ {dl[:, 1].max():.3g}°（φ は単精度の丸め）。", ""]

    # 4. T66 の範囲内
    yA = A["y"]
    m = ((yA[:, 0] <= S["c"][1]) & (yA[:, 1] <= S["phi"][1]) & (yA[:, 0] >= S["c"][0]) & (yA[:, 1] >= S["phi"][0]))
    out = os.path.join(d78, "t66_in_range.csv")
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["episode_name", "c_Pa", "phi_deg", "split_t66", "dev_over_4cm"])
        for i in np.flatnonzero(m):
            w.writerow([str(A["episode_name"][i]), yA[i, 0], yA[i, 1], str(A["split"][i]), bool(A["dev_over_4cm"][i])])
    sA = [str(A["split"][i]) for i in np.flatnonzero(m)]
    L += ["## 4. T66 の記録のうち新しい範囲に入るもの", "",
          f"- {int(m.sum())} 本（T66 の分け方で学習 {sA.count('train')}・検証 {sA.count('val')}・テスト {sA.count('test')}）。一覧：`{os.path.relpath(out, WS)}`。データセットには混ぜていない。", ""]

    L += [f"**総合：{'すべて一致' if ok_all else '食い違いあり'}**"]
    txt = "\n".join(L)
    print(txt)
    open(a.report, "w", encoding="utf-8").write(txt + "\n")


if __name__ == "__main__":
    main()
