"""
T67 手順4〜6 のまとめ：λ の選択、4つの版の RMSE の表、(iii) の ‖F̂^r_x‖ ÷ ‖F_x‖、4 本を除いた比較、散布図。

置き場所: analysis/pinn/summarize_t67.py
使い方（WSL 側の仮想環境。train_t67.py grid・exclude と baseline_t67.py の後）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/summarize_t67.py [--main iii]
出力：data/pinn/t67/summary_t67.md、fig_t67_scatter.png、fig_t67_val_curves.png
λ の選択：版ごとに、設定（λ_FEE・λ_r）の 5 seed の検証の規格化した RMSE の和（c/30 kPa・(φ − 25°)/25° の RMSE の和）の平均が最小のもの。
"""
import argparse
import glob
import json
import os
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
D = os.path.join(WS, "data/pinn/t67")
NAMES = {"i": "(i) FEE の項なし", "ii": "(ii) FEE（−F_x）あり・F^r なし", "iii": "(iii) FEE（−F_x）あり・F^r あり", "iv": "(iv) ベースライン（1 本ごとの FEE の最小二乗、−F_x）"}


def ms(x, f="{:.2f}"):
    x = np.asarray(x)
    return f"{f.format(x.mean())} ± {f.format(x.std(ddof=1))}" if len(x) > 1 else f.format(x.mean())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--main", default="iii", help="本命の版（散布図と 4 本を除いた比較に使う）")
    ap.add_argument("--also", default="i", help="参考の散布図を足す版（fig_t67_scatter_<版>.png）。空なら出さない")
    a = ap.parse_args()
    runs = [json.load(open(p)) for p in sorted(glob.glob(os.path.join(D, "runs", "*.json")))]
    groups = defaultdict(list)
    for r in runs:
        c = r["cfg"]
        groups[(c["variant"], c["lfee"], c["lr"], bool(c.get("exclude")))].append(r)
    L = []
    o = L.append
    o("# T67 PINN の第一版とベースラインの比較（テスト 30 本）\n")
    o("規格化した RMSE の和 = RMSE(c)/30 kPa ＋ RMSE(φ)/25°。PINN は 5 seed の平均 ± 標準偏差。λ は検証 30 本の規格化した RMSE の和（5 seed の平均）で選んだ。\n")
    o("## λ の候補ごとの検証の誤差（5 seed の平均）\n")
    o("| 版 | λ_FEE | λ_r | 検証の規格化した和 | テスト c [kPa] | テスト φ [°] | 止めたエポック（中央値） | 検証の誤差（最初 → 最良、平均） |")
    o("|---|---|---|---|---|---|---|---|")
    chosen = {}
    for v in ("i", "ii", "iii"):
        cand = [(k, g) for k, g in groups.items() if k[0] == v and not k[3]]
        for k, g in sorted(cand):
            vb = [r["val_best"] for r in g]
            o(f"| {v} | {k[1]} | {k[2]} | {ms(vb, '{:.4f}')} | {ms([r['result']['test']['rmse_c_kPa'] for r in g])} | "
              f"{ms([r['result']['test']['rmse_phi_deg'] for r in g])} | {int(np.median([r['best_epoch'] for r in g]))} | "
              f"{np.mean([r['val_first'] for r in g]):.3f} → {np.mean(vb):.3f} |")
        if cand:
            chosen[v] = min(cand, key=lambda kg: np.mean([r["val_best"] for r in kg[1]]))
    bl = np.load(os.path.join(D, "baseline_test.npz"))
    blv = np.load(os.path.join(D, "baseline_val.npz"))

    def rm(p, y):
        e = p - y
        return np.sqrt((e[:, 0] ** 2).mean()) / 1e3, np.sqrt((e[:, 1] ** 2).mean())

    bc, bp = rm(bl["pred"], bl["y"])
    bvc, bvp = rm(blv["pred"], blv["y"])
    o("\n## 4つの版のテスト 30 本の RMSE\n")
    o("| 版 | 選んだ λ | テスト c [kPa] | テスト φ [°] | テストの規格化した和 | 検証の規格化した和 | 雑音を足したテスト c [kPa]・φ [°]（参考） |")
    o("|---|---|---|---|---|---|---|")
    for v in ("i", "ii", "iii"):
        if v not in chosen:
            continue
        k, g = chosen[v]
        lam = "—" if v == "i" else (f"λ_FEE = {k[1]}" + (f"、λ_r = {k[2]}" if v == "iii" else ""))
        o(f"| {NAMES[v]} | {lam} | {ms([r['result']['test']['rmse_c_kPa'] for r in g])} | {ms([r['result']['test']['rmse_phi_deg'] for r in g])} | "
          f"{ms([r['result']['test']['norm_sum'] for r in g], '{:.4f}')} | {ms([r['val_best'] for r in g], '{:.4f}')} | "
          f"{ms([r['result']['test_noisy']['rmse_c_kPa'] for r in g])}・{ms([r['result']['test_noisy']['rmse_phi_deg'] for r in g])} |")
    o(f"| {NAMES['iv']} | — | {bc:.2f} | {bp:.2f} | {bc / 30 + bp / 25:.4f} | {bvc / 30 + bvp / 25:.4f} | — |")
    e = bl["pred"] - bl["y"]
    o(f"\n- ベースラインの偏り（テスト）：c {e[:, 0].mean() / 1e3:+.2f} kPa、φ {e[:, 1].mean():+.2f}°。範囲の端に張り付いた本数 {int(bl['at_bound'].sum())} / 30。"
      f"当てはめの残差 RMS の中央値 {np.median(bl['fit_rms_kN']):.2f} kN。推論にも −F_x（実機では測れない）を使う。")
    if "iii" in chosen:
        g = chosen["iii"][1]
        o(f"- (iii) のテストでの ‖F̂^r_x‖ ÷ ‖F_x‖（区切り 1〜12・30 本まとめて）：{ms([r['result']['test']['res_x_ratio'] for r in g], '{:.3f}')}"
          f"（1 本ごとの中央値 {ms([r['result']['test']['res_x_ratio_ep_median'] for r in g], '{:.3f}')}）。")

    # 4 本を除いた比較（本命の版。本命が (i) でなければ、参考に (i) も）
    mv = a.main
    o("\n## 深さのずれ 4 cm 超えの 4 本を学習から除いた比較\n")
    o("4 本はすべて学習側（除くと学習 236 本）。検証・テストは同じ 30 本。選んだ λ のまま 5 seed。\n")
    o("| 版 | 学習 | テスト c [kPa] | テスト φ [°] | テストの規格化した和 | 検証の規格化した和 |")
    o("|---|---|---|---|---|---|")
    for v in dict.fromkeys([mv, "i"]):
        if v not in chosen:
            continue
        k, g = chosen[v]
        ex = groups.get((k[0], k[1], k[2], True))
        lab_v = NAMES[v] + ("（本命）" if v == mv else "（参考）")
        for lab, gg in (("含める（240 本）", g), ("除く（236 本）", ex)):
            if gg:
                o(f"| {lab_v} | {lab} | {ms([r['result']['test']['rmse_c_kPa'] for r in gg])} | {ms([r['result']['test']['rmse_phi_deg'] for r in gg])} | "
                  f"{ms([r['result']['test']['norm_sum'] for r in gg], '{:.4f}')} | {ms([r['val_best'] for r in gg], '{:.4f}')} |")
            else:
                o(f"| {lab_v} | {lab} | （未実行） | | | |")

    md = "\n".join(L) + "\n"
    open(os.path.join(D, "summary_t67.md"), "w").write(md)
    print(md)

    import jpfont
    plt = jpfont.setup()
    # 散布図：本命の版（5 seed の平均）とベースライン（参考の版も別ファイルで）
    for sv, fname in ((mv, "fig_t67_scatter.png"), (a.also, f"fig_t67_scatter_{a.also}.png")):
        if not sv or sv not in chosen or (sv == mv and fname != "fig_t67_scatter.png"):
            continue
        g = chosen[sv][1]
        names = g[0]["result"]["test"]["names"]
        assert all(r["result"]["test"]["names"] == names for r in g)
        P = np.mean([np.array(r["result"]["test"]["pred"]) for r in g], 0)
        assert list(bl["episode_name"]) == names
        Y = bl["y"]
        fig, axs = plt.subplots(1, 2, figsize=(10, 4.6))
        for j, (ax, lab, s, lim) in enumerate(zip(axs, ("c [kPa]", "φ [°]"), (1e3, 1.0), ((0, 30), (25, 50)))):
            ax.plot(lim, lim, color="gray", lw=0.8, ls="--")
            ax.scatter(Y[:, j] / s, bl["pred"][:, j] / s, s=22, marker="x", color="#d62728",
                       label=f"(iv) ベースライン（RMSE {[bc, bp][j]:.2f}）")
            rr = np.sqrt(((P[:, j] - Y[:, j]) ** 2).mean()) / s
            ax.scatter(Y[:, j] / s, P[:, j] / s, s=22, color="#1f77b4", label=f"{NAMES[sv].split(' ')[0]} PINN・5 seed の平均（RMSE {rr:.2f}）")
            ax.set_xlim(lim[0] - 1, lim[1] + 1)
            ax.set_ylim(lim[0] - 1, lim[1] + 1)
            ax.set_aspect("equal")
            ax.set_xlabel(f"真値 {lab}")
            ax.set_ylabel(f"推定値 {lab}")
            ax.grid(alpha=0.3)
            ax.legend(loc="upper left", fontsize=8)
        fig.suptitle(f"テスト 30 本の推定値と真値（{NAMES[sv]}{'、本命' if sv == mv else '、参考'}）")
        fig.tight_layout()
        fig.savefig(os.path.join(D, fname), dpi=150)
    # 検証の誤差の推移（選んだ λ、seed 0）
    fig, ax = plt.subplots(figsize=(6.5, 4))
    for v, col in (("i", "C0"), ("ii", "C1"), ("iii", "C2")):
        if v in chosen:
            for r in chosen[v][1]:
                h = np.array(r["hist"])
                ax.plot(h[:, 0], h[:, 4], color=col, lw=0.8, alpha=0.7, label=NAMES[v] if r["cfg"]["seed"] == 0 else None)
    ax.set_yscale("log")
    ax.set_xlabel("エポック")
    ax.set_ylabel("検証の規格化した RMSE の和")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(D, "fig_t67_val_curves.png"), dpi=150)


if __name__ == "__main__":
    main()
