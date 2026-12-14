"""
T72 手順5：(i)・(v′)・区切り 1〜10 の (i)・(v′) をテスト 30 本でまとめる（参考に T69 の (iii)）。

置き場所: analysis/pinn/summarize_t72.py
使い方（WSL 側の仮想環境。train_t72.py grid・bins10・i12 の後）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/summarize_t72.py
出力：data/pinn/t72/summary_t72.md・.json、fig_t72_scatter.png、fig_t72_val_curves.png
λ_pen の選択：検証 30 本の規格化した和（5 seed の平均）が最小の設定（T67 と同じ）。
(i) は train_t72.py i12 の回し直し（T67 の (i) と予測が一致することを確かめて使う）。
seed ごとの差：同じ seed は初期値と雑音の乱数が同じなので、(v′) − (i) を seed ごとに対にして出す。
"""
import glob
import json
import os
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import summarize_t69 as S69                      # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
D72 = os.path.join(WS, "data/pinn/t72")
D67 = os.path.join(WS, "data/pinn/t67")
D69 = os.path.join(WS, "data/pinn/t69")
ms, fit_line = S69.ms, S69.fit_line


def msd(x, f="{:.2f}"):
    """符号つきの平均 ± 標準偏差（標準偏差には符号をつけない）"""
    x = np.asarray(x)
    return f"{('{:+' + f[2:]).format(x.mean())} ± {f.format(x.std(ddof=1))}"


def groups72():
    g = defaultdict(list)
    for p in sorted(glob.glob(os.path.join(D72, "runs", "*.json"))):
        r = json.load(open(p))
        c = r["cfg"]
        g[(c["variant"], c["lpen"], c["nb"])].append(r)
    for k in g:
        g[k].sort(key=lambda r: r["cfg"]["seed"])
    return g


def main():
    g = groups72()
    vp12 = {k: v for k, v in g.items() if k[0] == "vp" and k[2] == 12}
    kbest = min(vp12, key=lambda k: np.mean([r["val_best"] for r in vp12[k]]))
    lp = kbest[1]
    # (i) の回し直しが T67 と一致するか
    same = all(json.load(open(os.path.join(D67, "runs", f"i_lf0_lr0_s{r['cfg']['seed']}.json")))["result"]["test"]["pred"] == r["result"]["test"]["pred"]
               for r in g[("i", 0, 12)])
    ch69, _ = S69.chosen_runs(D69)
    rows = [("(i) 物理の項なし", "1〜12", g[("i", 0, 12)]),
            (f"(v′) F_pen の項（λ_pen = {lp}）", "1〜12", g[kbest]),
            ("(i) 物理の項なし", "1〜10", g[("i", 0, 10)]),
            (f"(v′) F_pen の項（λ_pen = {lp}）", "1〜10", g[("vp", lp, 10)]),
            ("（参考）T69 の (iii) FEE（Q_w）＋F^r", "1〜12", ch69["iii"][1])]
    names = rows[0][2][0]["result"]["test"]["names"]
    assert all(r["result"]["test"]["names"] == names for _, _, gg in rows for r in gg)
    Y = np.load(os.path.join(D69, "baseline_test.npz"))["y"]
    assert list(np.load(os.path.join(D69, "baseline_test.npz"))["episode_name"]) == names
    L, J = [], {}
    o = L.append
    o("# T72 F_pen の記録を教師にした PINN (v′)（テスト 30 本）\n")
    o("規格化した和 = RMSE(c)/30 kPa ＋ RMSE(φ)/25°。5 seed の平均 ± 標準偏差。λ_pen は検証 30 本の規格化した和（5 seed の平均）で選んだ。"
      f"(i) は train_t72.py で回し直したもので、T67 の (i) とテストの予測が{'すべて一致した' if same else '一致しなかった'}。\n")
    J["i_reproduces_t67"] = same

    o("## λ_pen の候補（区切り 1〜12、5 seed の平均）\n")
    o("| λ_pen | 検証の規格化した和 | テスト c [kPa] | テスト φ [°] | 止めたエポック（中央値） |")
    o("|---|---|---|---|---|")
    for k in sorted(vp12):
        gg = vp12[k]
        o(f"| {k[1]} | {ms([r['val_best'] for r in gg], '{:.4f}')} | {ms([r['result']['test']['rmse_c_kPa'] for r in gg])} | "
          f"{ms([r['result']['test']['rmse_phi_deg'] for r in gg])} | {int(np.median([r['best_epoch'] for r in gg]))} |")
    o(f"\n→ λ_pen = {lp} を選んだ。")

    o("\n## テスト 30 本の RMSE・偏り・傾き\n")
    o("| 版 | 入力の区切り | テスト c [kPa] | テスト φ [°] | テストの規格化した和 | 検証の規格化した和 | 偏り c [kPa]・φ [°] | c の傾き | φ の傾き | 雑音を足したテスト c・φ | 止めたエポック（中央値） |")
    o("|---|---|---|---|---|---|---|---|---|---|---|")
    J["table"] = []
    for lab, nb, gg in rows:
        P = np.mean([np.array(r["result"]["test"]["pred"]) for r in gg], 0)
        e = (P - Y).mean(0)
        fc = np.array([fit_line(Y[:, 0] / 1e3, np.array(r["result"]["test"]["pred"])[:, 0] / 1e3) for r in gg])
        fp = np.array([fit_line(Y[:, 1], np.array(r["result"]["test"]["pred"])[:, 1]) for r in gg])
        rc = [r["result"]["test"]["rmse_c_kPa"] for r in gg]
        rp = [r["result"]["test"]["rmse_phi_deg"] for r in gg]
        ns = [r["result"]["test"]["norm_sum"] for r in gg]
        nc = np.mean([r["result"]["test_noisy"]["rmse_c_kPa"] for r in gg])
        npp = np.mean([r["result"]["test_noisy"]["rmse_phi_deg"] for r in gg])
        o(f"| {lab} | {nb} | {ms(rc)} | {ms(rp)} | {ms(ns, '{:.4f}')} | {ms([r['val_best'] for r in gg], '{:.4f}')} | {e[0] / 1e3:+.2f}・{e[1]:+.2f} | "
          f"{ms(fc[:, 0])} | {ms(fp[:, 0])} | {nc:.2f}・{npp:.2f} | {int(np.median([r['best_epoch'] for r in gg]))} |")
        J["table"].append(dict(label=lab, bins=nb, rmse_c=[float(np.mean(rc)), float(np.std(rc, ddof=1))],
                               rmse_phi=[float(np.mean(rp)), float(np.std(rp, ddof=1))], norm_sum=[float(np.mean(ns)), float(np.std(ns, ddof=1))],
                               bias=[float(e[0] / 1e3), float(e[1])], c_slope=float(fc[:, 0].mean()), phi_slope=float(fp[:, 0].mean())))
    o("\n- 偏りは 5 seed の平均の推定値で出した。傾きは seed ごとに推定値を真値に直線で当てはめた傾きの平均 ± 標準偏差。")

    # seed ごとの対の差
    o("\n## seed ごとの対の差（同じ seed どうし、テスト）\n")
    o("| 比べるもの | Δ RMSE c [kPa] | Δ RMSE φ [°] | Δ 規格化した和 | 和が小さくなった seed |")
    o("|---|---|---|---|---|")
    J["paired"] = []
    for la, a, b in (("(v′) − (i)、区切り 1〜12", rows[1][2], rows[0][2]), ("(v′) − (i)、区切り 1〜10", rows[3][2], rows[2][2]),
                     ("(i)：区切り 1〜10 − 1〜12", rows[2][2], rows[0][2]), ("(v′)：区切り 1〜10 − 1〜12", rows[3][2], rows[1][2])):
        dc = np.array([x["result"]["test"]["rmse_c_kPa"] - y["result"]["test"]["rmse_c_kPa"] for x, y in zip(a, b)])
        dp = np.array([x["result"]["test"]["rmse_phi_deg"] - y["result"]["test"]["rmse_phi_deg"] for x, y in zip(a, b)])
        dn = np.array([x["result"]["test"]["norm_sum"] - y["result"]["test"]["norm_sum"] for x, y in zip(a, b)])
        o(f"| {la} | {msd(dc)} | {msd(dp)} | {msd(dn, '{:.4f}')} | {int((dn < 0).sum())} / {len(dn)} |")
        J["paired"].append(dict(label=la, d_c=dc.tolist(), d_phi=dp.tolist(), d_norm=dn.tolist()))

    # ĉ での L_pen
    o("\n## 推定した ĉ での L_pen（テスト 30 本、区切り 1〜10）\n")
    lpt = rows[0][2][0]["result"]["test"]["l_pen_true"]
    o(f"真の c を入れたときの L_pen：{lpt:.4f}（式の当てはまりの残り）。\n")
    o("| 版 | 入力の区切り | L_pen(ĉ) | L_pen(ĉ) − L_pen(c) |")
    o("|---|---|---|---|")
    J["l_pen_test"] = dict(true=lpt)
    for lab, nb, gg in rows[:4]:
        x = np.array([r["result"]["test"]["l_pen_hat"] for r in gg])
        o(f"| {lab} | {nb} | {ms(x, '{:.4f}')} | {msd(x - lpt, '{:.4f}')} |")
        J["l_pen_test"][f"{lab} {nb}"] = x.tolist()

    # 損失の大きさの比
    o("\n## λ_pen·L_pen と教師あり項の大きさ（学習の平均、5 seed）\n")
    o("| 版 | 入力の区切り | 教師あり項（最初のエポック） | L_pen（最初） | λ·L_pen ÷ 教師あり（最初） | 教師あり項（最良のエポック） | L_pen（最良） | λ·L_pen ÷ 教師あり（最良） |")
    o("|---|---|---|---|---|---|---|---|")
    J["loss_ratio"] = []
    for lab, nb, gg in (rows[1], rows[3]):
        h0 = np.array([r["hist"][0] for r in gg])
        hb = np.array([r["hist"][r["best_epoch"]] for r in gg])
        o(f"| {lab} | {nb} | {ms(h0[:, 1], '{:.4f}')} | {ms(h0[:, 2], '{:.3f}')} | {ms(lp * h0[:, 2] / h0[:, 1], '{:.2f}')} | "
          f"{ms(hb[:, 1], '{:.4f}')} | {ms(hb[:, 2], '{:.3f}')} | {ms(lp * hb[:, 2] / hb[:, 1], '{:.2f}')} |")
        J["loss_ratio"].append(dict(label=f"{lab} {nb}", start=float(np.mean(lp * h0[:, 2] / h0[:, 1])), best=float(np.mean(lp * hb[:, 2] / hb[:, 1]))))
    h0i = np.array([r["hist"][0] for r in rows[0][2]])
    hbi = np.array([r["hist"][r["best_epoch"]] for r in rows[0][2]])
    o(f"\n- 参考：(i)（区切り 1〜12、勾配には入れない）の L_pen は最初 {ms(h0i[:, 2], '{:.3f}')}、最良のエポック {ms(hbi[:, 2], '{:.3f}')}。")

    md = "\n".join(L) + "\n"
    open(os.path.join(D72, "summary_t72.md"), "w").write(md)
    json.dump(J, open(os.path.join(D72, "summary_t72.json"), "w"), ensure_ascii=False, indent=1)
    print(md)

    # ---- 図
    import jpfont
    plt = jpfont.setup()
    fig, axs = plt.subplots(1, 2, figsize=(10, 4.6))
    for j, (ax, lab, s, lim) in enumerate(zip(axs, ("c [kPa]", "φ [°]"), (1e3, 1.0), ((0, 30), (25, 50)))):
        ax.plot(lim, lim, color="gray", lw=0.8, ls="--")
        for (tag, nb, gg), col, mk in ((rows[0], "#1f77b4", "o"), (rows[1], "#ff7f0e", "^")):
            P = np.mean([np.array(r["result"]["test"]["pred"]) for r in gg], 0)
            rr = np.sqrt(((P[:, j] - Y[:, j]) ** 2).mean()) / s
            ax.scatter(Y[:, j] / s, P[:, j] / s, s=24, marker=mk, color=col, alpha=0.85, label=f"{tag}（RMSE {rr:.2f}）")
        ax.set_xlim(lim[0] - 1, lim[1] + 1)
        ax.set_ylim(lim[0] - 1, lim[1] + 1)
        ax.set_aspect("equal")
        ax.set_xlabel(f"真値 {lab}")
        ax.set_ylabel(f"推定値 {lab}")
        ax.grid(alpha=0.3)
        ax.legend(loc="upper left", fontsize=8)
    fig.suptitle("テスト 30 本の推定値と真値（入力は区切り 1〜12、5 seed の平均）")
    fig.tight_layout()
    fig.savefig(os.path.join(D72, "fig_t72_scatter.png"), dpi=150)

    fig, ax = plt.subplots(figsize=(6.5, 4))
    for (tag, nb, gg), col, ls in zip(rows[:4], ("C0", "C1", "C0", "C1"), ("-", "-", ":", ":")):
        for r in gg:
            h = np.array(r["hist"])
            ax.plot(h[:, 0], h[:, 4], color=col, lw=0.8, alpha=0.7, ls=ls, label=f"{tag}・区切り {nb}" if r["cfg"]["seed"] == 0 else None)
    ax.set_yscale("log")
    ax.set_xlabel("エポック")
    ax.set_ylabel("検証の規格化した RMSE の和")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(D72, "fig_t72_val_curves.png"), dpi=150)


if __name__ == "__main__":
    main()
