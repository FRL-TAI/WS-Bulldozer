"""
T79：(i) の新しい範囲での評価（テスト 30 本の誤差、散布図、T77 の基準点の記録での誤差と下限の照らし合わせ、
T66 の範囲内の本での誤差、T66 の範囲内の本を学習に足した場合）。

置き場所: analysis/pinn/summarize_t79.py
使い方（WSL 側の仮想環境。ワークスペース直下で。train_t79.py main・export の後）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/summarize_t79.py
出力（data/pinn/t79/）：summary_t79.md、summary_t79.json、fig_t79_scatter.png、fig_t79_refs.png

推定値は 5 seed の (c, φ) の平均（推論のノードと同じ）を主にし、seed ごとの値の平均 ± 標準偏差を添える。
範囲比は新しい範囲の幅（c 10 kPa、φ 20°）で割った値。
基準点の記録：T77 の base（各 15 本、data/design/t77）と dirt_1 の base（15 本、data/design/t60・t61）。作業は同じ
（深さ 12 cm・0.5 m/s）なので、bull_ope.estimation.features で CSV から 63 入力を作り、学習の z 値の統計で推論する。
下限は T77 の組A・雑音の下限 ×1 の点推定（data/design/t77/report_t77.md の §2）。
"""
import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(WS, "src", "bull_ope"))
import train_t79 as T                            # noqa: E402
from bull_ope.estimation.features import features_from_csv   # noqa: E402

OUT = os.path.join(WS, "data/pinn/t79")
W = np.array([10.0, 20.0])                       # 範囲の幅：c [kPa]、φ [°]
VARIANTS = {"main": ("", "本番（学習 240 本）"), "excl": ("_excl", "4 cm 超えの 12 本を学習から除く（228 本）"),
            "add66": ("_add66", "T66 の範囲内 79 本を学習に足す（319 本）")}
# T77 の下限（組A、雑音の下限 ×1、点推定）：c [kPa]、φ [°]、c–φ の相関
REFS = {"dirt_1": (2.1, 39.98, 0.37, 4.21, -0.16, ["data/design/t60/run_*", "data/design/t61/run_*"], "ex_design_d12_base"),
        "c2f30": (2.0, 30.0, 0.41, 4.26, -0.27, ["data/design/t77/run_*"], "ex_design_d12_c2f30_base"),
        "c8f30": (8.0, 30.0, 0.42, 2.89, -0.03, ["data/design/t77/run_*"], "ex_design_d12_c8f30_base"),
        "c8f40": (8.0, 40.0, 0.51, 3.91, -0.14, ["data/design/t77/run_*"], "ex_design_d12_c8f40_base"),
        "c5f35": (5.0, 35.0, 0.43, 5.55, -0.42, ["data/design/t77/run_*"], "ex_design_d12_c5f35_base")}


class NetNP:
    """runs/*.json の重みで numpy の順伝播（seed 1 つ）"""

    def __init__(self, r):
        w = {k: np.array(v) for k, v in r["weights"].items()}
        self.w = (w["body.0.weight"], w["body.0.bias"], w["body.2.weight"], w["body.2.bias"], w["head.weight"], w["head.bias"])
        self.mu, self.sd = np.array(r["mu"]), np.array(r["sd"])
        self.cs, self.p0, self.ps = r["scales"]

    def __call__(self, X):
        W1, b1, W2, b2, W3, b3 = self.w
        h = np.tanh(((X - self.mu) / self.sd) @ W1.T + b1)
        h = np.tanh(h @ W2.T + b2)
        s = 1 / (1 + np.exp(-(h @ W3.T + b3)))
        return np.c_[s[:, 0] * self.cs / 1e3, self.p0 + s[:, 1] * self.ps]      # c [kPa]、φ [°]


def metrics(pred, y):
    """pred・y：(N, 2) の [c kPa, φ °]。RMSE・MAE・最大誤差・平均の偏り"""
    e = pred - y
    return dict(rmse=np.sqrt((e ** 2).mean(0)), mae=np.abs(e).mean(0), max=np.abs(e).max(0), bias=e.mean(0))


def load_runs(suffix):
    return [json.load(open(os.path.join(OUT, "runs", f"t78_i_s{s}{suffix}.json"))) for s in T.SEEDS]


def ref_inputs():
    X, info = {}, {}
    for k, (c, p, *_r, pats, name) in REFS.items():
        files = []
        for pat in pats:
            for j in sorted(glob.glob(os.path.join(WS, pat, "episodes.jsonl"))):
                for line in open(j, encoding="utf-8"):
                    if line.strip():
                        r = json.loads(line)
                        if r["episode_name"] == name and r.get("status") == "ok":
                            files.append(os.path.join(os.path.dirname(j), r["file"]))
        X[k] = np.array([features_from_csv(f)[0] for f in files])
        assert np.isfinite(X[k]).all(), k
        info[k] = len(files)
    return X, info


def f3(v):
    return f"{v:.2f}"


def main():
    D = T.load("t78")
    te = np.where(D["split"] == "test")[0]
    y_te = np.c_[D["y"][te, 0] / 1e3, D["y"][te, 1]]
    nets, rep, L = {}, {}, []
    L += ["# T79 (i) の新しい範囲での評価", "",
          "推定値は 5 seed の平均（推論のノードと同じ）。括弧は seed ごとの値の平均 ± 標準偏差。範囲比は c 10 kPa・φ 20° で割った値。", ""]
    # 1. テスト 30 本
    L += ["## 1. テスト 30 本", "", "| 版 | 学習の本数 | 止まったエポック | c RMSE [kPa]（範囲比） | c MAE | c 最大 | φ RMSE [°]（範囲比） | φ MAE | φ 最大 | c 偏り | φ 偏り |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    preds = {}
    for v, (suf, lab) in VARIANTS.items():
        runs = load_runs(suf)
        nets[v] = [NetNP(r) for r in runs]
        for r in runs:
            assert r["result"]["test"]["names"] == list(D["names"][te])
        ps = np.array([np.array(r["result"]["test"]["pred"]) / [1e3, 1] for r in runs])     # (5, 30, 2)
        # 書き出した重みの順伝播と学習時の予測が合うか
        assert np.abs(np.array([n(D["X"][te]) for n in nets[v]]) - ps).max() < 1e-9
        ens = ps.mean(0)
        preds[v] = (ps, ens)
        m = metrics(ens, y_te)
        per = [metrics(p, y_te) for p in ps]
        ms = {k: (np.mean([q[k] for q in per], 0), np.std([q[k] for q in per], 0)) for k in ("rmse", "mae", "max")}
        rep[v] = dict(label=lab, n_train=runs[0]["n_train"], best_epochs=[r["best_epoch"] for r in runs],
                      ensemble={k: x.tolist() for k, x in m.items()},
                      seed_mean={k: a.tolist() for k, (a, b) in ms.items()}, seed_sd={k: b.tolist() for k, (a, b) in ms.items()})
        L.append(f"| {lab} | {runs[0]['n_train']} | {', '.join(str(r['best_epoch']) for r in runs)} | "
                 f"{f3(m['rmse'][0])}（{m['rmse'][0] / W[0]:.3f}）［{f3(ms['rmse'][0][0])} ± {f3(ms['rmse'][1][0])}］ | {f3(m['mae'][0])} | {f3(m['max'][0])} | "
                 f"{f3(m['rmse'][1])}（{m['rmse'][1] / W[1]:.3f}）［{f3(ms['rmse'][0][1])} ± {f3(ms['rmse'][1][1])}］ | {f3(m['mae'][1])} | {f3(m['max'][1])} | "
                 f"{m['bias'][0]:+.2f} | {m['bias'][1]:+.2f} |")
    # T67 の (i)（前の範囲）を参考に
    t67 = [json.load(open(os.path.join(WS, "data/pinn/t67/runs", f"i_lf0_lr0_s{s}.json"))) for s in T.SEEDS]
    D66 = T.load("t66")
    te66 = np.where(D66["split"] == "test")[0]
    y66 = np.c_[D66["y"][te66, 0] / 1e3, D66["y"][te66, 1]]
    e66 = np.array([np.array(r["result"]["test"]["pred"]) / [1e3, 1] for r in t67]).mean(0)
    m66 = metrics(e66, y66)
    rep["t67_i_ensemble"] = {k: x.tolist() for k, x in m66.items()}
    L += ["", f"参考：T67 の (i)（前の範囲 c 0〜30 kPa・φ 25〜50°、5 seed の平均）は c RMSE {f3(m66['rmse'][0])} kPa（範囲比 {m66['rmse'][0] / 30:.3f}）・"
          f"φ {f3(m66['rmse'][1])}°（{m66['rmse'][1] / 25:.3f}）、最大 c {f3(m66['max'][0])}・φ {f3(m66['max'][1])}。", ""]
    # テストの 1 本ごと（本番）
    ps, ens = preds["main"]
    L += ["### テストの 1 本ごと（本番、5 seed の平均）", "", "| エピソード | c 真値 | ĉ | 誤差 | φ 真値 | φ̂ | 誤差 | seed の幅 c・φ |", "|---|---|---|---|---|---|---|---|"]
    order = np.argsort(D["y"][te, 0])
    for i in order:
        L.append(f"| {D['names'][te][i]} | {y_te[i, 0]:.2f} | {ens[i, 0]:.2f} | {ens[i, 0] - y_te[i, 0]:+.2f} | {y_te[i, 1]:.2f} | {ens[i, 1]:.2f} | "
                 f"{ens[i, 1] - y_te[i, 1]:+.2f} | {np.ptp(ps[:, i, 0]):.2f}・{np.ptp(ps[:, i, 1]):.2f} |")
    # 2. 基準点
    Xr, nref = ref_inputs()
    L += ["", "## 2. T77 の基準点の記録（base 各 15 本）での誤差と、同定可能性の下限", "",
          "1 本ごとの推定値（5 seed の平均）の、15 本の平均の偏り・標準偏差・RMSE。下限は T77 の組A（1 回の作業、点推定）。", "",
          "| 基準点 | (c, φ) | 本数 | ĉ の偏り [kPa] | ĉ の標準偏差 | ĉ の RMSE | c の下限 | φ̂ の偏り [°] | φ̂ の標準偏差 | φ̂ の RMSE | φ の下限 | ĉ–φ̂ の相関（下限の相関） |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    rep["refs"] = {}
    for k, (c, p, lc, lp, rho, *_x) in REFS.items():
        y = np.array([c, p])
        pr = np.array([n(Xr[k]) for n in nets["main"]]).mean(0)          # (15, 2)
        b, s = pr.mean(0) - y, pr.std(0, ddof=1)
        r = np.sqrt(((pr - y) ** 2).mean(0))
        cr = float(np.corrcoef(pr[:, 0], pr[:, 1])[0, 1])
        rep["refs"][k] = dict(n=nref[k], y=y.tolist(), bias=b.tolist(), sd=s.tolist(), rmse=r.tolist(), corr=cr, bound=[lc, lp], bound_corr=rho,
                              pred=pr.tolist(), by_variant={v: (np.array([n(Xr[k]) for n in nets[v]]).mean(0).mean(0) - y).tolist() for v in VARIANTS})
        L.append(f"| {k} | ({c:g}, {p:g}) | {nref[k]} | {b[0]:+.2f} | {s[0]:.2f} | {r[0]:.2f} | {lc:.2f} | {b[1]:+.2f} | {s[1]:.2f} | {r[1]:.2f} | {lp:.2f} | {cr:+.2f}（{rho:+.2f}） |")
    # 雑音の下限 ×1 を入力に足した場合（下限の Σ と同じ雑音を含めた比較。1 本あたり 20 回、乱数は固定）
    L += ["", "入力に雑音の下限（noise_floor.json、×1）を足した場合（1 本あたり 20 回、本番）：", "",
          "| 基準点 | ĉ の偏り | ĉ の標準偏差 | ĉ の RMSE | c の下限 | φ̂ の偏り | φ̂ の標準偏差 | φ̂ の RMSE | φ の下限 |", "|---|---|---|---|---|---|---|---|---|"]
    rng = np.random.default_rng(79)
    for k, (c, p, lc, lp, *_x) in REFS.items():
        y = np.array([c, p])
        Xn = np.repeat(Xr[k], 20, 0)
        Xn = Xn + rng.normal(0, 1, Xn.shape) * D["floor"]
        pr = np.array([n(Xn) for n in nets["main"]]).mean(0)
        b, s = pr.mean(0) - y, pr.std(0, ddof=1)
        r = np.sqrt(((pr - y) ** 2).mean(0))
        rep["refs"][k]["noisy"] = dict(bias=b.tolist(), sd=s.tolist(), rmse=r.tolist())
        L.append(f"| {k} | {b[0]:+.2f} | {s[0]:.2f} | {r[0]:.2f} | {lc:.2f} | {b[1]:+.2f} | {s[1]:.2f} | {r[1]:.2f} | {lp:.2f} |")
    Xn = np.repeat(D["X"][te], 20, 0)
    Xn = Xn + rng.normal(0, 1, Xn.shape) * D["floor"]
    prn = np.array([n(Xn) for n in nets["main"]]).mean(0)
    mn = metrics(prn, np.repeat(y_te, 20, 0))
    rep["main"]["test_noisy_ensemble"] = {k: x.tolist() for k, x in mn.items()}
    L += ["", f"テスト 30 本に同じ雑音を足した場合（本番）：c RMSE {f3(mn['rmse'][0])} kPa・φ {f3(mn['rmse'][1])}°。"]
    L += ["", "版ごとの平均の偏り（c [kPa]・φ [°]）：", "", "| 基準点 | " + " | ".join(VARIANTS[v][1] for v in VARIANTS) + " |", "|---|" + "---|" * len(VARIANTS)]
    for k in REFS:
        L.append(f"| {k} | " + " | ".join(f"{rep['refs'][k]['by_variant'][v][0]:+.2f}・{rep['refs'][k]['by_variant'][v][1]:+.2f}" for v in VARIANTS) + " |")
    # テストの本のうち基準点の近く（範囲比の距離 ≤ 0.15）
    L += ["", "テストの本のうち基準点に近いもの（範囲比の距離 ≤ 0.15、本番）：", ""]
    yn = y_te / W
    for k, (c, p, lc, lp, *_x) in REFS.items():
        dist = np.hypot(*(yn - np.array([c, p]) / W).T)
        near = np.where(dist <= 0.15)[0]
        s = "、".join(f"{D['names'][te][i][-4:]}（{y_te[i, 0]:.1f}, {y_te[i, 1]:.1f}）誤差 c {ens[i, 0] - y_te[i, 0]:+.2f}・φ {ens[i, 1] - y_te[i, 1]:+.2f}" for i in near[np.argsort(dist[near])])
        L.append(f"- {k}（下限 c {lc:.2f} kPa・φ {lp:.2f}°）：{s if len(near) else 'なし'}")
    # 3. T66 の範囲内の 79 本（別の収集、本番と 4 cm 除きの版では学習に使っていない）
    D66all = dict(np.load(os.path.join(WS, "data/pinn/t66/dataset.npz")))
    import csv
    keep = [r["episode_name"] for r in csv.DictReader(open(os.path.join(WS, "data/pinn/t78/t66_in_range.csv")))]
    m66i = np.isin(D66all["episode_name"].astype(str), keep)
    X66 = T.inputs(D66all)[m66i]
    y66i = np.c_[D66all["y"][m66i, 0] / 1e3, D66all["y"][m66i, 1]]
    L += ["", "## 3. T66 の記録のうち新しい範囲に入る 79 本（別の収集。本番・4 cm 除きでは学習に使っていない）", "",
          "| 版 | c RMSE [kPa] | c MAE | c 最大 | φ RMSE [°] | φ MAE | φ 最大 | c 偏り | φ 偏り |", "|---|---|---|---|---|---|---|---|---|"]
    rep["t66_in_range"] = {}
    for v in ("main", "excl"):
        pr = np.array([n(X66) for n in nets[v]]).mean(0)
        m = metrics(pr, y66i)
        rep["t66_in_range"][v] = {k: x.tolist() for k, x in m.items()}
        L.append(f"| {VARIANTS[v][1]} | {f3(m['rmse'][0])} | {f3(m['mae'][0])} | {f3(m['max'][0])} | {f3(m['rmse'][1])} | {f3(m['mae'][1])} | {f3(m['max'][1])} | "
                 f"{m['bias'][0]:+.2f} | {m['bias'][1]:+.2f} |")
    open(os.path.join(OUT, "summary_t79.md"), "w").write("\n".join(L) + "\n")
    json.dump(rep, open(os.path.join(OUT, "summary_t79.json"), "w"), ensure_ascii=False, indent=1,
              default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o))
    plot(y_te, preds["main"], rep)
    print("\n".join(L))


def plot(y, pe, rep):
    import jpfont
    plt = jpfont.setup()
    ps, ens = pe
    fig, axs = plt.subplots(1, 2, figsize=(9.0, 4.3))
    for j, (ax, lab, lim) in enumerate(zip(axs, ("c [kPa]", "φ [°]"), ((0, 10), (25, 45)))):
        lo, hi = ps[:, :, j].min(0), ps[:, :, j].max(0)
        ax.vlines(y[:, j], lo, hi, color="#9ec5f0", linewidth=2.0, zorder=2, label="seed の幅（5 seed）")
        ax.scatter(y[:, j], ens[:, j], s=28, c="#257de0", edgecolors="white", linewidths=0.8, zorder=3, label="推定値（5 seed の平均）")
        ax.plot(lim, lim, color="#666666", linewidth=0.8, zorder=1)
        ax.set_xlim(lim[0] - 0.03 * (lim[1] - lim[0]), lim[1] + 0.03 * (lim[1] - lim[0]))
        ax.set_ylim(*ax.get_xlim())
        ax.set_aspect("equal")
        ax.set_xlabel(f"真値 {lab}")
        ax.set_ylabel(f"推定値 {lab}")
        m = rep["main"]["ensemble"]
        ax.set_title(f"{'c' if j == 0 else 'φ'}：RMSE {m['rmse'][j]:.2f}{' kPa' if j == 0 else '°'}（範囲比 {m['rmse'][j] / W[j]:.3f}）", fontsize=10)
        ax.grid(color="#e6e6e6", linewidth=0.6, zorder=0)
        for k in ("top", "right"):
            ax.spines[k].set_visible(False)
    axs[0].legend(loc="upper left", frameon=False, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig_t79_scatter.png"), dpi=150)
    plt.close(fig)
    # 基準点：15 本の推定値の散らばりと、下限（1σ）の楕円の代わりに ±下限の十字
    fig, ax = plt.subplots(figsize=(6.4, 5.0))
    for k, r in rep["refs"].items():
        y0 = np.array(r["y"])
        pr = np.array(r["pred"])
        ax.scatter(pr[:, 0], pr[:, 1], s=14, c="#257de0", alpha=0.7, edgecolors="none", zorder=3)
        lc, lp = r["bound"]
        ax.errorbar(y0[0], y0[1], xerr=lc, yerr=lp, fmt="D", ms=7, mfc="none", mec="#191919", ecolor="#191919", elinewidth=1.2, capsize=3, zorder=4)
        ax.annotate(k, y0, textcoords="offset points", xytext=(8, 6), fontsize=8.5, color="#191919")
    ax.scatter([], [], s=14, c="#257de0", label="base の 1 本ごとの推定値（5 seed の平均）")
    ax.errorbar([], [], xerr=[], yerr=[], fmt="D", mfc="none", mec="#191919", ecolor="#191919", label="真値 ± 同定可能性の下限（T77）")
    ax.set_xlim(-0.4, 10.4)
    ax.set_ylim(24, 46)
    ax.set_xlabel("c [kPa]")
    ax.set_ylabel("φ [°]")
    ax.grid(color="#e6e6e6", linewidth=0.6, zorder=0)
    for k in ("top", "right"):
        ax.spines[k].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=1, frameon=False, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig_t79_refs.png"), dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
