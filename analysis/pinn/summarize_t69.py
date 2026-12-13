"""
T69 手順4：Q_w で学習し直した (ii)・(iii) を、T67 の (i)〜(iv) と並べてまとめる。

置き場所: analysis/pinn/summarize_t69.py
使い方（WSL 側の仮想環境。train_t69.py grid・baseline の後）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/summarize_t69.py
出力：data/pinn/t69/summary_t69.md・summary_t69.json、fig_t69_scatter.png（T69 の (iii) と (i)）、fig_t69_val_curves.png
λ の選択：summarize_t67.py と同じ（版ごとに、検証の規格化した RMSE の和の 5 seed の平均が最小の設定）。
判定：T69 の (ii)・(iii) のテストの規格化した和（5 seed の平均）が、(i) の範囲（平均 ± 標準偏差、0.190 ± 0.028）の
  下にあるか・中にあるか・上にあるか（decisions/2026-12-13_T68の未解決の扱いとQ_wでの学習のし直し.md の決定2）。
"""
import glob
import json
import os
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
D67 = os.path.join(WS, "data/pinn/t67")
D69 = os.path.join(WS, "data/pinn/t69")
NAMES = {"i": "(i) FEE の項なし", "ii": "(ii) FEE あり・F^r なし", "iii": "(iii) FEE あり・F^r あり", "iv": "(iv) ベースライン"}


def ms(x, f="{:.2f}"):
    x = np.asarray(x)
    return f"{f.format(x.mean())} ± {f.format(x.std(ddof=1))}" if len(x) > 1 else f.format(x.mean())


def chosen_runs(d):
    groups = defaultdict(list)
    for p in sorted(glob.glob(os.path.join(d, "runs", "*.json"))):
        r = json.load(open(p))
        c = r["cfg"]
        if c.get("exclude"):
            continue
        groups[(c["variant"], c["lfee"], c["lr"])].append(r)
    ch = {}
    for v in ("i", "ii", "iii"):
        cand = [(k, g) for k, g in groups.items() if k[0] == v]
        if cand:
            ch[v] = min(cand, key=lambda kg: np.mean([r["val_best"] for r in kg[1]]))
    return ch, groups


def rm(p, y):
    e = p - y
    return np.sqrt((e[:, 0] ** 2).mean()) / 1e3, np.sqrt((e[:, 1] ** 2).mean())


def fit_line(y, p):
    """推定値 p を真値 y に直線で当てはめた傾きと決定係数"""
    A = np.c_[y, np.ones_like(y)]
    (a, b), *_ = np.linalg.lstsq(A, p, rcond=None)
    r2 = 1 - ((p - A @ [a, b]) ** 2).sum() / ((p - p.mean()) ** 2).sum()
    return a, r2


def main():
    ch67, _ = chosen_runs(D67)
    ch69, g69 = chosen_runs(D69)
    bl67, bl69 = np.load(os.path.join(D67, "baseline_test.npz")), np.load(os.path.join(D69, "baseline_test.npz"))
    blv67, blv69 = np.load(os.path.join(D67, "baseline_val.npz")), np.load(os.path.join(D69, "baseline_val.npz"))
    names = ch67["i"][1][0]["result"]["test"]["names"]
    assert list(bl69["episode_name"]) == names and list(bl67["episode_name"]) == names
    Y = bl67["y"]
    L, J = [], {}
    o = L.append
    o("# T69 Q_w での (ii)・(iii) の学習のし直し（テスト 30 本）\n")
    o("規格化した和 = RMSE(c)/30 kPa ＋ RMSE(φ)/25°。PINN は 5 seed の平均 ± 標準偏差。λ は検証 30 本の規格化した和（5 seed の平均）で選んだ。"
      "T69 は FEE の Q を Q_w（くさびの上面の荷重、学習の損失にだけ使う）にした。(i) は T67 の結果。\n")

    o("## λ の候補ごとの検証の誤差（T69、5 seed の平均）\n")
    o("| 版 | λ_FEE | λ_r | 検証の規格化した和 | テスト c [kPa] | テスト φ [°] | 止めたエポック（中央値） |")
    o("|---|---|---|---|---|---|---|")
    for k, g in sorted(g69.items()):
        o(f"| {k[0]} | {k[1]} | {k[2]} | {ms([r['val_best'] for r in g], '{:.4f}')} | {ms([r['result']['test']['rmse_c_kPa'] for r in g])} | "
          f"{ms([r['result']['test']['rmse_phi_deg'] for r in g])} | {int(np.median([r['best_epoch'] for r in g]))} |")

    o("\n## テスト 30 本の RMSE（T67 と T69）\n")
    o("| 版 | Q | 選んだ λ | テスト c [kPa] | テスト φ [°] | テストの規格化した和 | 検証の規格化した和 | 偏り c [kPa]・φ [°]（5 seed の平均の推定値） |")
    o("|---|---|---|---|---|---|---|---|")
    rows = [("i", "—", ch67), ("ii", "今の Q（T67）", ch67), ("iii", "今の Q（T67）", ch67), ("ii", "Q_w（T69）", ch69), ("iii", "Q_w（T69）", ch69)]
    J["table"] = []
    for v, q, ch in rows:
        k, g = ch[v]
        lam = "—" if v == "i" else (f"λ_FEE = {k[1]}" + (f"、λ_r = {k[2]}" if v == "iii" else ""))
        P = np.mean([np.array(r["result"]["test"]["pred"]) for r in g], 0)
        e = (P - Y).mean(0)
        ns = [r["result"]["test"]["norm_sum"] for r in g]
        o(f"| {NAMES[v]} | {q} | {lam} | {ms([r['result']['test']['rmse_c_kPa'] for r in g])} | {ms([r['result']['test']['rmse_phi_deg'] for r in g])} | "
          f"{ms(ns, '{:.4f}')} | {ms([r['val_best'] for r in g], '{:.4f}')} | {e[0] / 1e3:+.2f}・{e[1]:+.2f} |")
        J["table"].append(dict(variant=v, Q=q, lam=list(k[1:]), norm_sum_mean=float(np.mean(ns)), norm_sum_sd=float(np.std(ns, ddof=1)),
                               rmse_c=float(np.mean([r['result']['test']['rmse_c_kPa'] for r in g])),
                               rmse_phi=float(np.mean([r['result']['test']['rmse_phi_deg'] for r in g]))))
    for lab, bl, blv in (("今の Q（T67）", bl67, blv67), ("Q_w（T69）", bl69, blv69)):
        bc, bp = rm(bl["pred"], bl["y"])
        vc, vp = rm(blv["pred"], blv["y"])
        e = (bl["pred"] - bl["y"]).mean(0)
        o(f"| {NAMES['iv']}（参考、推論に −F_x と Q を使う） | {lab} | — | {bc:.2f} | {bp:.2f} | {bc / 30 + bp / 25:.4f} | {vc / 30 + vp / 25:.4f} | "
          f"{e[0] / 1e3:+.2f}・{e[1]:+.2f}（範囲の端 {int(bl['at_bound'].sum())} / 30） |")

    # FEE の項と教師あり項の大きさの比（学習の始め）、‖F^r_x‖ ÷ ‖F_x‖
    o("\n## FEE の項と教師あり項の大きさ（選んだ λ、最初のエポックの学習の平均、5 seed）\n")
    o("| 版 | Q | 教師あり項 | FEE の項（λ を掛ける前） | λ_FEE × FEE の項 ÷ 教師あり項 | 最良のエポックでの λ_FEE × FEE ÷ 教師あり | (iii) の ‖F̂^r_x‖ ÷ ‖F_x‖（テスト） |")
    o("|---|---|---|---|---|---|---|")
    J["loss_ratio"] = []
    for v, q, ch in rows[1:]:
        k, g = ch[v]
        h0 = np.array([r["hist"][0] for r in g])
        hb = np.array([r["hist"][r["best_epoch"]] for r in g])
        lf = k[1]
        rr = ms([r["result"]["test"]["res_x_ratio"] for r in g], "{:.3f}") if v == "iii" else "—"
        o(f"| {NAMES[v]} | {q} | {ms(h0[:, 1], '{:.4f}')} | {ms(h0[:, 2], '{:.3f}')} | {ms(lf * h0[:, 2] / h0[:, 1], '{:.2f}')} | "
          f"{ms(lf * hb[:, 2] / hb[:, 1], '{:.2f}')} | {rr} |")
        J["loss_ratio"].append(dict(variant=v, Q=q, start=float(np.mean(lf * h0[:, 2] / h0[:, 1])),
                                    best=float(np.mean(lf * hb[:, 2] / hb[:, 1]))))

    # 推定値を真値に当てはめた傾きと決定係数
    o("\n## 推定値を真値に直線で当てはめた傾きと決定係数（テスト 30 本、seed ごと → 5 seed の平均 ± 標準偏差）\n")
    o("| 版 | Q | φ の傾き | φ の決定係数 | c の傾き | c の決定係数 |")
    o("|---|---|---|---|---|---|")
    J["fit"] = []
    for v, q, ch in (("i", "—", ch67), ("iii", "今の Q（T67）", ch67), ("iii", "Q_w（T69）", ch69), ("ii", "Q_w（T69）", ch69)):
        g = ch[v][1]
        fp = np.array([fit_line(Y[:, 1], np.array(r["result"]["test"]["pred"])[:, 1]) for r in g])
        fc = np.array([fit_line(Y[:, 0] / 1e3, np.array(r["result"]["test"]["pred"])[:, 0] / 1e3) for r in g])
        o(f"| {NAMES[v]} | {q} | {ms(fp[:, 0])} | {ms(fp[:, 1])} | {ms(fc[:, 0])} | {ms(fc[:, 1])} |")
        J["fit"].append(dict(variant=v, Q=q, phi_slope=float(fp[:, 0].mean()), phi_r2=float(fp[:, 1].mean()),
                             c_slope=float(fc[:, 0].mean()), c_r2=float(fc[:, 1].mean())))

    # 判定
    ni = np.array([r["result"]["test"]["norm_sum"] for r in ch67["i"][1]])
    lo, hi = ni.mean() - ni.std(ddof=1), ni.mean() + ni.std(ddof=1)
    o(f"\n## 判定（決定2）\n")
    o(f"(i) の範囲：{ni.mean():.4f} ± {ni.std(ddof=1):.4f}（{lo:.4f}〜{hi:.4f}）。\n")
    J["judge"] = {}
    for v in ("ii", "iii"):
        x = np.array([r["result"]["test"]["norm_sum"] for r in ch69[v][1]])
        m = x.mean()
        j = "下回る" if m < lo else ("入る" if m <= hi else "上回る")
        o(f"- T69 の {NAMES[v]}：{m:.4f} ± {x.std(ddof=1):.4f} → (i) の範囲を**{j}**。")
        J["judge"][v] = dict(mean=float(m), sd=float(x.std(ddof=1)), verdict=j)
    md = "\n".join(L) + "\n"
    open(os.path.join(D69, "summary_t69.md"), "w").write(md)
    json.dump(J, open(os.path.join(D69, "summary_t69.json"), "w"), ensure_ascii=False, indent=1)
    print(md)

    # ---- 図
    import jpfont
    plt = jpfont.setup()
    fig, axs = plt.subplots(1, 2, figsize=(10, 4.6))
    for j, (ax, lab, s, lim) in enumerate(zip(axs, ("c [kPa]", "φ [°]"), (1e3, 1.0), ((0, 30), (25, 50)))):
        ax.plot(lim, lim, color="gray", lw=0.8, ls="--")
        for v, ch, col, mk, tag in (("i", ch67, "#1f77b4", "o", "(i) FEE の項なし"), ("iii", ch69, "#ff7f0e", "^", "(iii) Q_w（T69）")):
            P = np.mean([np.array(r["result"]["test"]["pred"]) for r in ch[v][1]], 0)
            rr = np.sqrt(((P[:, j] - Y[:, j]) ** 2).mean()) / s
            ax.scatter(Y[:, j] / s, P[:, j] / s, s=24, marker=mk, color=col, alpha=0.85, label=f"{tag}（RMSE {rr:.2f}）")
        ax.set_xlim(lim[0] - 1, lim[1] + 1)
        ax.set_ylim(lim[0] - 1, lim[1] + 1)
        ax.set_aspect("equal")
        ax.set_xlabel(f"真値 {lab}")
        ax.set_ylabel(f"推定値 {lab}")
        ax.grid(alpha=0.3)
        ax.legend(loc="upper left", fontsize=8)
    fig.suptitle("テスト 30 本の推定値と真値（PINN・5 seed の平均）")
    fig.tight_layout()
    fig.savefig(os.path.join(D69, "fig_t69_scatter.png"), dpi=150)

    fig, ax = plt.subplots(figsize=(6.5, 4))
    for v, ch, col, tag in (("i", ch67, "C0", "(i) FEE の項なし"), ("ii", ch67, "C1", "(ii) 今の Q（T67）"), ("iii", ch67, "C2", "(iii) 今の Q（T67）"),
                            ("ii", ch69, "C3", "(ii) Q_w（T69）"), ("iii", ch69, "C4", "(iii) Q_w（T69）")):
        for r in ch[v][1]:
            h = np.array(r["hist"])
            ax.plot(h[:, 0], h[:, 4], color=col, lw=0.8, alpha=0.7, ls="--" if ch is ch67 and v != "i" else "-",
                    label=tag if r["cfg"]["seed"] == 0 else None)
    ax.set_yscale("log")
    ax.set_xlabel("エポック")
    ax.set_ylabel("検証の規格化した RMSE の和")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(D69, "fig_t69_val_curves.png"), dpi=150)


if __name__ == "__main__":
    main()
