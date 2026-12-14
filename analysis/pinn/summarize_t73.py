"""
T73 手順4：ラベルつきの学習本数 N ごとの (i)・(v′)・(v″) をテスト 30 本でまとめる。

置き場所: analysis/pinn/summarize_t73.py
使い方（WSL 側の仮想環境。train_t73.py all の後）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/summarize_t73.py
出力：data/pinn/t73/summary_t73.md・.json、fig_t73_curve.png（学習曲線）、fig_t73_delta.png（同じ seed どうしの差）
決定：notes の decisions/2026-12-14_データを減らしたときの物理の項の効きを確かめる.md
- λ_pen は N・版ごとに、検証 30 本の規格化した和（10 seed の平均）が最小のもの。
- Δ は同じ seed どうしの差（(v′) − (i)、(v″) − (i)）。t = 平均 ÷ (標準偏差/√10)。
  判定：平均 < 0 かつ t ≤ −2 のとき「効いた」。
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
D73 = os.path.join(WS, "data/pinn/t73")
NS = (240, 120, 60, 30, 15)
VN = {"i": "(i)", "vp": "(v′)", "vpp": "(v″)"}
COL = {"i": "#6b6b6b", "vp": "#2a6fdb", "vpp": "#e07b00"}
MET = (("norm_sum", "規格化した和", 1.0), ("rmse_c_kPa", "c [kPa]", 1.0), ("rmse_phi_deg", "φ [°]", 1.0))


def ms(x, f="{:.2f}"):
    x = np.asarray(x, float)
    return f"{f.format(x.mean())} ± {f.format(x.std(ddof=1))}"


def sms(x, f="{:.2f}"):
    x = np.asarray(x, float)
    return f"{('{:+' + f[2:]).format(x.mean())} ± {f.format(x.std(ddof=1))}"


def load():
    g = defaultdict(list)
    for p in sorted(glob.glob(os.path.join(D73, "runs", "*.json"))):
        r = json.load(open(p))
        c = r["cfg"]
        g[(c["variant"], c["lpen"], c["N"])].append(r)
    for k in g:
        g[k].sort(key=lambda r: r["cfg"]["seed"])
    return g


def chosen(g):
    ch, lam = {}, {}
    for n in NS:
        ch[("i", n)] = g[("i", 0, n)]
        lam[("i", n)] = "—"
        for v in ("vp", "vpp"):
            ks = [k for k in g if k[0] == v and k[2] == n]
            kb = min(ks, key=lambda k: np.mean([r["result"]["val"]["norm_sum"] for r in g[k]]))
            ch[(v, n)], lam[(v, n)] = g[kb], kb[1]
    for k, rs in ch.items():
        assert [r["cfg"]["seed"] for r in rs] == list(range(10)), k
    return ch, lam


def main():
    g = load()
    ch, lam = chosen(g)
    L, J = [], dict(table={}, delta={}, coef={}, lam={}, stop={})
    o = L.append
    o("# T73：ラベルつきの学習本数 N を減らしたときの (i)・(v′)・(v″)（summarize_t73.py の出力）\n")
    o(f"- 学習した本数：{sum(len(v) for v in g.values())}（(i) 5 N × 10 seed、(v′)・(v″) は λ_pen ∈ {{0.1, 1}} × 5 N × 10 seed）。")
    o("- λ_pen は N・版ごとに検証 30 本の規格化した和（10 seed の平均）で選んだ。値はテスト 30 本の 10 seed の平均 ± 標準偏差（RMSE は seed ごとの RMSE）。")
    o("- 偏りは（推定 − 真値）のテスト 30 本の平均。\n")

    o("## 1. N・版ごとのテスト 30 本\n")
    o("| N | 版 | λ_pen | c の RMSE [kPa] | φ の RMSE [°] | 規格化した和 | c の偏り [kPa] | φ の偏り [°] | 止めたエポックの中央値 | エポック 0 で最良の seed |")
    o("|---|---|---|---|---|---|---|---|---|---|")
    for n in NS:
        for v in ("i", "vp", "vpp"):
            rs = ch[(v, n)]
            te = [r["result"]["test"] for r in rs]
            be = [r["best_epoch"] for r in rs]
            row = dict(lam=lam[(v, n)], **{m: [t[m] for t in te] for m in ("rmse_c_kPa", "rmse_phi_deg", "norm_sum", "bias_c_kPa", "bias_phi_deg")},
                       best_epoch=be)
            J["table"][f"{v}_N{n}"] = row
            o(f"| {n} | {VN[v]} | {lam[(v, n)]} | {ms(row['rmse_c_kPa'])} | {ms(row['rmse_phi_deg'])} | {ms(row['norm_sum'], '{:.3f}')} | "
              f"{sms(row['bias_c_kPa'])} | {sms(row['bias_phi_deg'])} | {np.median(be):.0f} | {sum(b == 0 for b in be)} |")
    J["lam"] = {f"{k[0]}_N{k[1]}": v for k, v in lam.items()}

    o("\n## 2. 同じ seed どうしの差 Δ（テスト 30 本）\n")
    o("t = 平均 ÷ (標準偏差/√10)。判定は「平均 < 0 かつ t ≤ −2」で ○（効いた）。小さくなった seed は Δ < 0 の数（10 中）。\n")
    o("| N | 差 | 指標 | 平均 | 標準偏差 | t | 小さくなった seed | 判定 |")
    o("|---|---|---|---|---|---|---|---|")
    verdict = {}
    for n in NS:
        for v in ("vp", "vpp"):
            for m, lab, _ in MET:
                d = np.array([b["result"]["test"][m] - a["result"]["test"][m] for a, b in zip(ch[("i", n)], ch[(v, n)])])
                mu, sd = d.mean(), d.std(ddof=1)
                tt = mu / (sd / np.sqrt(len(d))) if sd > 0 else float("nan")
                ok = bool(mu < 0 and tt <= -2)
                J["delta"][f"{v}_N{n}_{m}"] = dict(d=d.tolist(), mean=float(mu), sd=float(sd), t=float(tt), n_neg=int((d < 0).sum()), ok=ok)
                verdict[(n, v, m)] = ok
                nd = 3 if m == "norm_sum" else 2
                o(f"| {n} | {VN[v]} − (i) | {lab} | {mu:+.{nd}f} | {sd:.{nd}f} | {tt:+.2f} | {(d < 0).sum()} | {'○' if ok else '×'} |")

    o("\n## 3. 決定②の判定（規格化した和）\n")
    o("| N | (v′) | (v″) | c で効いた | φ で効いた |")
    o("|---|---|---|---|---|")
    for n in NS:
        cs = "・".join(VN[v] for v in ("vp", "vpp") if verdict[(n, v, "rmse_c_kPa")]) or "なし"
        ps = "・".join(VN[v] for v in ("vp", "vpp") if verdict[(n, v, "rmse_phi_deg")]) or "なし"
        o(f"| {n} | {'○' if verdict[(n, 'vp', 'norm_sum')] else '×'} | {'○' if verdict[(n, 'vpp', 'norm_sum')] else '×'} | {cs} | {ps} |")

    o("\n## 4. ラベルつき N 本で当てはめ直した F_pen の係数（10 seed）\n")
    o("| N | a_pen | b_pen [kN] | σ_pen [kN] |")
    o("|---|---|---|---|")
    for n in NS:
        cf = [r["coef"] for r in ch[("i", n)]]
        a, b, s = ([c[k] for c in cf] for k in ("a_pen", "b_pen", "sigma_pen"))
        J["coef"][f"N{n}"] = dict(a_pen=a, b_pen=b, sigma_pen=s)
        sd = lambda x: np.std(x, ddof=1)        # noqa: E731
        o(f"| {n} | {np.mean(a):.3f} ± {sd(a):.3f} | {np.mean(b):.3f} ± {sd(b):.3f} | {np.mean(s):.2f} ± {sd(s):.2f} |")

    o("\n## 5. 止める条件（N = 15 でエポック 0 で最良になった seed）\n")
    for v in ("i", "vp", "vpp"):
        k = sum(r["best_epoch"] == 0 for r in ch[(v, 15)])
        kall = sum(r["best_epoch"] == 0 for kk, rs in g.items() if kk[0] == v and kk[2] == 15 for r in rs)
        nall = sum(len(rs) for kk, rs in g.items() if kk[0] == v and kk[2] == 15)
        J["stop"][v] = dict(chosen=k, all=kall, n_all=nall)
        o(f"- {VN[v]}：選んだ λ で {k}/10、λ の候補すべてで {kall}/{nall}。")

    o("\n## 6. L_pen（推定した ĉ、テスト 30 本、その N の係数で計算）\n")
    o("| N | (i) | (v′) | (v″) |")
    o("|---|---|---|---|")
    for n in NS:
        o(f"| {n} | " + " | ".join(ms([r["result"]["test"]["l_pen_hat"] for r in ch[(v, n)]], "{:.3f}") for v in ("i", "vp", "vpp")) + " |")

    sec = sum(r["seconds"] for rs in g.values() for r in rs)
    o(f"\n- 学習の CPU 時間の合計 {sec / 60:.1f} 分（1 本あたり中央値 {np.median([r['seconds'] for rs in g.values() for r in rs]):.1f} s）。")
    open(os.path.join(D73, "summary_t73.md"), "w").write("\n".join(L) + "\n")
    json.dump(J, open(os.path.join(D73, "summary_t73.json"), "w"), indent=1)
    figs(ch)
    print("\n".join(L))


def figs(ch):
    import jpfont
    plt = jpfont.setup()
    xs = np.array(NS)
    # 学習曲線
    fig, ax = plt.subplots(1, 2, figsize=(10, 4))
    for j, (m, lab) in enumerate((("rmse_c_kPa", "c の RMSE [kPa]"), ("rmse_phi_deg", "φ の RMSE [°]"))):
        for k, v in enumerate(("i", "vp", "vpp")):
            Y = np.array([[r["result"]["test"][m] for r in ch[(v, n)]] for n in NS])
            mu, sd = Y.mean(1), Y.std(1, ddof=1)
            xo = xs * (1 + 0.03 * (k - 1))
            ax[j].fill_between(xo, mu - sd, mu + sd, color=COL[v], alpha=0.15, lw=0)
            ax[j].plot(xo, mu, "o-", color=COL[v], lw=1.6, ms=5, label=VN[v])
        ax[j].set_xscale("log")
        ax[j].set_xticks(xs)
        ax[j].set_xticklabels([str(n) for n in xs])
        ax[j].minorticks_off()
        ax[j].set_xlabel("ラベルつきの学習本数 N")
        ax[j].set_ylabel(lab)
        ax[j].set_ylim(bottom=0)
        ax[j].grid(alpha=0.3)
    ax[0].legend(frameon=False)
    fig.suptitle("テスト 30 本の RMSE（10 seed の平均 ± 標準偏差）")
    fig.tight_layout()
    fig.savefig(os.path.join(D73, "fig_t73_curve.png"), dpi=150)
    plt.close(fig)
    # Δ
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.8))
    for j, (m, lab, _) in enumerate(MET):
        for k, v in enumerate(("vp", "vpp")):
            D = np.array([[b["result"]["test"][m] - a["result"]["test"][m] for a, b in zip(ch[("i", n)], ch[(v, n)])] for n in NS])
            mu, se = D.mean(1), D.std(1, ddof=1) / np.sqrt(D.shape[1])
            xo = xs * (1 + 0.04 * (k - 0.5))
            ax[j].errorbar(xo, mu, yerr=2 * se, fmt="o-", color=COL[v], lw=1.4, ms=5, capsize=3, label=f"{VN[v]} − (i)")
        ax[j].axhline(0, color="gray", lw=0.8)
        ax[j].set_xscale("log")
        ax[j].set_xticks(xs)
        ax[j].set_xticklabels([str(n) for n in xs])
        ax[j].minorticks_off()
        ax[j].set_xlabel("ラベルつきの学習本数 N")
        ax[j].set_ylabel(f"Δ {lab}")
        ax[j].grid(alpha=0.3)
    ax[0].legend(frameon=False)
    fig.suptitle("同じ seed どうしの差 Δ（10 seed の平均、ひげは ±2 × 標準誤差。0 より下で物理の項がよくした）")
    fig.tight_layout()
    fig.savefig(os.path.join(D73, "fig_t73_delta.png"), dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
