"""T83b8 段1：terrain_truth の格子から作った h0_grid・地形 3 成分を、今の値（soil_truth）と並べる。

  python3 analysis/agx242/check_t83b8.py [data/agx242/t83/h0_grid]

出力（同じフォルダ）：
  h0.csv        記録ごとの ground_h0（ground_ahead の中央値）・h0_grid・差・格子の数・待った時間
  terrain3.csv  記録ごとの区切り（features.py と同じ 0.625 m × 13、running の使う行）の平均の、今の値と格子の値
  summary.md    土質ごとの h0 の差（平均・|差| の 95% 点・最大）、地形 3 成分の相対差の分布
"""
import glob
import importlib.util
import os
import re
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location(
    "features", os.path.join(ROOT, "src/bull_ope/bull_ope/estimation/features.py"))
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)

TERR = ("vis_net_pos", "vis_net_neg", "pile_volume_vis_wide")


def seg_means(df, cols):
    """features.py と同じ行の選び方・区切りで、cols の区切りごとの平均（13 × len(cols)）"""
    keep, run = F.select_rows({c: df[c].to_numpy() for c in ("phase", "t", "target_depth", "depth")})
    out = np.full((F.N_BIN, len(cols)), np.nan)
    if keep is None:
        return out
    idx = run[keep]
    d = df.iloc[idx]
    d = d[d["distance"] < F.L_TASK]
    k = np.floor(d["distance"].to_numpy() / F.BIN).astype(int)
    for b in range(F.N_BIN):
        sel = k == b
        if sel.any():
            out[b] = d.loc[sel, list(cols)].mean().to_numpy()
    return out


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data/agx242/t83/h0_grid")
    h0_rows, t_rows = [], []
    paths = glob.glob(os.path.join(base, "*", "*.csv")) + glob.glob(os.path.join(base, "*", "run_*", "ep*.csv"))
    for path in sorted(paths):
        name = os.path.basename(path)
        # エピソードの記録だけ（ep0000_<名前>.csv・<日時>_<名前>.csv。episodes.csv・_heightgrid.csv などは除く）
        if name.endswith(("_heightgrid.csv", "_compaction.csv")) or not re.match(r"^(ep\d{4}|\d{8}_\d{6})_", name):
            continue
        df = pd.read_csv(path)
        # 書きかけ（raising まで進んでいない）・h0_grid のない記録は除く
        if "h0_grid" not in df or not (df["phase"] == "raising").any():
            continue
        group = os.path.relpath(path, base).split(os.sep)[0]   # base・c0f25 など（collect_data は run_*/ の下）
        r0 = df.iloc[0]
        h0_rows.append(dict(group=group, file=name, label_c=r0.get("label_c"), label_phi=r0.get("label_phi"),
                            ground_h0=r0["ground_h0"], h0_grid=r0["h0_grid"], diff=r0["h0_grid"] - r0["ground_h0"],
                            h0_grid_n=r0["h0_grid_n"], h0_grid_wait=r0["h0_grid_wait"]))
        if group == "pile_push":
            continue
        a = seg_means(df, TERR)
        g = seg_means(df, tuple(f"grid_{c}" for c in TERR))
        for b in range(F.N_BIN):
            for j, c in enumerate(TERR):
                t_rows.append(dict(group=group, file=name, bin=b, col=c, now=a[b, j], grid=g[b, j],
                                   rel=(g[b, j] - a[b, j]) / a[b, j] if abs(a[b, j]) > 1e-9 else np.nan))
    h0 = pd.DataFrame(h0_rows)
    tr = pd.DataFrame(t_rows)
    h0.to_csv(os.path.join(base, "h0.csv"), index=False)
    tr.to_csv(os.path.join(base, "terrain3.csv"), index=False)

    L = ["# T83b8 段1：h0_grid・地形 3 成分と今の値の比べ", ""]
    L += ["## h0（h0_grid − ground_h0）[mm]", "",
          "| 土 | 本数 | 平均 | \\|差\\| の 95% 点 | \\|差\\| の最大 | 格子の数（最小） | 待った時間の最大 [s] |", "|---|---|---|---|---|---|---|"]
    for grp, d in list(h0.groupby("group")) + [("すべて", h0)]:
        ad = d["diff"].abs()
        L.append(f"| {grp} | {len(d)} | {d['diff'].mean() * 1e3:+.2f} | {np.percentile(ad, 95) * 1e3:.2f} | "
                 f"{ad.max() * 1e3:.2f} | {int(d['h0_grid_n'].min())} | {d['h0_grid_wait'].max():.2f} |")
    ok = np.percentile(h0["diff"].abs(), 95) <= 0.01
    L += ["", f"止める条件（|差| の 95% 点 > 0.01 m）：{'当たらない' if ok else '当たる'}", ""]

    L += ["## 地形 3 成分：区切りの平均の相対差（格子 ÷ 今 − 1）", "",
          "区切り 12（7.5〜8.125 m、(i) の入力）と、区切り 1〜12 のすべて。", "",
          "| 成分 | 区切り | 本数 | 中央値 | 5% 点 | 95% 点 | 今の値の中央値 [m³] | 格子の値の中央値 [m³] |",
          "|---|---|---|---|---|---|---|---|"]
    for c in TERR:
        for lab, sel in (("12", tr["bin"] == 12), ("1〜12", tr["bin"].between(1, 12))):
            d = tr[(tr["col"] == c) & sel].dropna(subset=["rel"])
            if not len(d):
                continue
            q = np.percentile(d["rel"], [50, 5, 95])
            L.append(f"| {c} | {lab} | {len(d)} | {q[0]:+.3f} | {q[1]:+.3f} | {q[2]:+.3f} | "
                     f"{d['now'].median():.3f} | {d['grid'].median():.3f} |")
    L += ["", "土ごと（区切り 12）：", "", "| 土 | 成分 | 本数 | 相対差の中央値 | 最小 | 最大 |", "|---|---|---|---|---|---|"]
    for (grp, c), d in tr[tr["bin"] == 12].dropna(subset=["rel"]).groupby(["group", "col"]):
        L.append(f"| {grp} | {c} | {len(d)} | {d['rel'].median():+.3f} | {d['rel'].min():+.3f} | {d['rel'].max():+.3f} |")
    open(os.path.join(base, "summary.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
