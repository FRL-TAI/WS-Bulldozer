"""
T66：学習データのまとめ（(c, φ) の散布図、列の値の範囲、(c, φ) と相関の強い列）。

置き場所: analysis/pinn/summarize_t66.py
使い方（コンテナ内、ワークスペース直下。build_dataset.py の後）:
  python3 analysis/pinn/summarize_t66.py [--out data/pinn/t66]
  python3 analysis/pinn/summarize_t66.py --set t78 --out data/pinn/t78   # T78（新しい範囲）
出力：<out>/fig_<set>_points.png、<out>/summary_<set>.md
"""
import argparse
import csv
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
COL = {"train": "#257de0", "val": "#f47230", "test": "#00b894"}   # dataviz の既定の分類色 1〜3
LAB = {"train": "学習", "val": "検証", "test": "テスト"}
# 点の組ごとの図の範囲（ex_pinn.SETS の範囲 ± 少し）と、図に載せる解析の基準点（T77 の 4 点は t78 だけ）
AXES = {"t66": ((-1, 31), (24, 51)), "t78": ((-0.4, 10.4), (24, 46))}
REFS = {"t66": [], "t78": [(2.0, 30.0), (8.0, 30.0), (8.0, 40.0), (5.0, 35.0)]}


def plot(out, d, dropped, set_name="t66"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    for f in ("Noto Sans CJK JP", "IPAexGothic", "IPAGothic", "TakaoGothic"):
        if any(f in x.name for x in matplotlib.font_manager.fontManager.ttflist):
            plt.rcParams["font.family"] = f
            break
    fig, ax = plt.subplots(figsize=(6.0, 4.6))
    y, sp, over = d["y"], d["split"], d["dev_over_4cm"]
    for s in ("train", "val", "test"):
        m = sp == s
        ax.scatter(y[m, 0] / 1e3, y[m, 1], s=30, c=COL[s], edgecolors="white", linewidths=1.0, label=f"{LAB[s]}（{m.sum()}）", zorder=3)
    if over.any():
        ax.scatter(y[over, 0] / 1e3, y[over, 1], s=110, facecolors="none", edgecolors="#191919", linewidths=1.2,
                   label=f"深さのずれ > 4 cm（{over.sum()}）", zorder=4)
    if dropped:
        ax.scatter([x["c"] / 1e3 for x in dropped], [x["phi"] for x in dropped], s=60, marker="x", c="#191919",
                   linewidths=1.6, label=f"除いた点（NG・記録なし、{len(dropped)}）", zorder=5)
    ax.scatter([2.1], [39.98], s=120, marker="*", c="#666666", edgecolors="white", linewidths=1.0, label="dirt_1（解析の基準）", zorder=6)
    if REFS[set_name]:
        r = np.array(REFS[set_name])
        ax.scatter(r[:, 0], r[:, 1], s=90, marker="D", facecolors="none", edgecolors="#666666", linewidths=1.4,
                   label="T77 の基準点", zorder=6)
    ax.set_xlabel("c [kPa]")
    ax.set_ylabel("φ [°]")
    ax.set_xlim(*AXES[set_name][0])
    ax.set_ylim(*AXES[set_name][1])
    ax.grid(color="#e6e6e6", linewidth=0.6, zorder=0)
    for k in ("top", "right"):
        ax.spines[k].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.14), ncol=3, frameon=False, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(os.path.join(out, f"fig_{set_name}_points.png"), dpi=150)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/pinn/t66")
    ap.add_argument("--set", default="t66", choices=sorted(AXES))
    a = ap.parse_args()
    out = os.path.join(WS, a.out)
    d = dict(np.load(os.path.join(out, "dataset.npz")))
    src = json.load(open(os.path.join(out, "dataset_sources.json"), encoding="utf-8"))
    plot(out, d, src["dropped"], a.set)

    y, seq, cols, terr, tcols, cnt = d["y"], d["seq"], list(d["seq_cols"]), d["terr"], list(d["terr_cols"]), d["seq_count"]
    L = [f"# {a.set.upper()} の学習データのまとめ", "", f"- 記録 {len(y)} 本、除いた点 {len(src['dropped'])} 本", ""]
    dv = d["dev95"] * 100
    L += [f"- 深さのずれの 95% 点 [cm]：中央値 {np.nanmedian(dv):.2f}、95% 点 {np.nanpercentile(dv, 95):.2f}、最大 {np.nanmax(dv):.2f}、"
          f"4 cm 超 {int(d['dev_over_4cm'].sum())} 本",
          f"- 失速の行がある記録 {int((d['stall_frac'] > 0).sum())} 本（最大の割合 {np.nanmax(d['stall_frac']):.3f}）",
          f"- 区切りごとの、行がない記録の数：{', '.join(str(int((cnt[:, b] == 0).sum())) for b in range(cnt.shape[1]))}（区切り 0〜12）", ""]
    # 列の範囲と相関（区切りの平均は、行がある区切りの平均を記録ごとに取ってから見る）
    L += ["## 列の値の範囲と、(c, φ) との相関", "",
          "区切りの列は、区切り 2〜12 の平均（記録ごと）で見た。相関はピアソン（全記録）。地形は最後の区切りの値。", "",
          "| 列 | 入力 | 最小 | 中央値 | 最大 | r(c) | r(φ) |", "|---|---|---|---|---|---|---|"]
    feats = {}
    for j, c in enumerate(cols):
        feats[c] = (np.nanmean(seq[:, 2:, j], axis=1), bool(d["seq_input"][j]))
    feats["Fx の区切り12 − 区切り2"] = (seq[:, 12, cols.index("Fx")] - seq[:, 2, cols.index("Fx")], False)
    feats["drive の区切り12 − 区切り2"] = (seq[:, 12, cols.index("drive")] - seq[:, 2, cols.index("drive")], True)
    for j, c in enumerate(tcols):
        feats[c] = (terr[:, j], True)
    for c, (v, inp) in feats.items():
        ok = np.isfinite(v)
        rc = np.corrcoef(v[ok], y[ok, 0])[0, 1]
        rp = np.corrcoef(v[ok], y[ok, 1])[0, 1]
        L.append(f"| {c} | {'○' if inp else '—'} | {np.min(v[ok]):.3g} | {np.median(v[ok]):.3g} | {np.max(v[ok]):.3g} | {rc:+.2f} | {rp:+.2f} |")
    # 区切りごとの相関（drive・Fx）
    L += ["", "## 区切りごとの相関（drive・lift・Fx）", "", "| 区切り | " + " | ".join(f"{c} r(c) | {c} r(φ)" for c in ("drive", "lift", "Fx")) + " |",
          "|---|" + "---|" * 6]
    for b in range(seq.shape[1]):
        cells = []
        for c in ("drive", "lift", "Fx"):
            v = seq[:, b, cols.index(c)]
            ok = np.isfinite(v)
            if ok.sum() < 10:
                cells += ["—", "—"]
                continue
            cells += [f"{np.corrcoef(v[ok], y[ok, 0])[0, 1]:+.2f}", f"{np.corrcoef(v[ok], y[ok, 1])[0, 1]:+.2f}"]
        L.append(f"| {b} | " + " | ".join(cells) + " |")
    txt = "\n".join(L) + "\n"
    open(os.path.join(out, f"summary_{a.set}.md"), "w").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
