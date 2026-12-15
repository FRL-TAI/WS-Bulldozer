"""
T81：(i)（T79 の本番：t78 の学習 240 本、5 seed）を同じ設定・同じ乱数で学習し直し、エポックごとの c・φ の誤差を記録して図にする。

置き場所: analysis/pinn/curve_t81.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/curve_t81.py train   # 5 seed を学習し、data/pinn/t81/curve_s*.json と repro_t79.json を書く
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/curve_t81.py plot    # 図と表（data/pinn/t81/fig_*.png・summary_t81.md）
決定・指示：notes の handoff/NEXT.md の T81

学習は train_t79.py の train_one と同じ（load・Net・HP・乱数の使い方・呼ぶ順は train_t79.py のものをそのまま読み込む）。違いは次だけ：
  - 各エポックの終わりに、学習 240 本（雑音なし）・検証 30 本の c・φ の RMSE（元の単位）を記録する。予測は乱数を使わないので、学習の乱数の流れは変わらない。
  - 早期終了の条件を満たしても抜けず、最大エポック（3000）まで学習と記録を続ける。最良のエポック・止まったエポックは、
    train_t79.py と同じ規則で、止まった時点で固定する（止まった後に検証がよくなっても更新しない）。
  - エポックの番号は 0 始まり（train_t79.py の best_epoch と同じ）。図と表では 1 始まり（= 番号 + 1）で書く。
"""
import argparse
import json
import math
import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import train_t79 as T   # noqa: E402

WS = T.WS
OUT = "data/pinn/t81"
T79_RUNS = "data/pinn/t79/runs"
REF_TEST = dict(c=0.59, phi=3.00)               # T79 のテスト 30 本の RMSE（5 seed の平均の予測）
REF_BOUND = dict(c=(0.37, 0.51), phi=(2.89, 5.55))   # T77 の 5 つの基準点の下限（実機で測れる力＋地形）の範囲

torch.set_default_dtype(torch.float64)


def train_one(seed):
    HP = T.HP
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    rng = np.random.default_rng(1000 + seed)
    D = T.load("t78")
    cs, p0, ps = D["scales"]
    t = lambda a: torch.as_tensor(a)            # noqa: E731
    idx = {s: np.where(D["split"] == s)[0] for s in ("train", "val", "test")}
    z = lambda X: (X - D["mu"]) / D["sd"]       # noqa: E731
    net = T.Net(D["X"].shape[1], 0, HP["hidden"])
    opt = torch.optim.Adam(net.parameters(), lr=HP["lr"], weight_decay=HP["wd"])
    best, best_ep, best_state, stop_ep = math.inf, -1, None, None
    tr = idx["train"]

    def predict(ii):
        net.eval()
        with torch.no_grad():
            th, _ = net(t(z(D["X"][ii])))
        net.train()
        return th.numpy()

    def rmse_units(ii):
        th = predict(ii)
        e = th - D["Y"][ii]
        r = np.sqrt((e ** 2).mean(0))
        return float(r[0] * cs / 1e3), float(r[1] * ps)     # c [kPa]、φ [deg]

    rec = dict(sup=[], val_norm=[], train_c=[], train_phi=[], val_c=[], val_phi=[], val_min_all=None)
    t0 = time.time()
    for ep in range(HP["max_epochs"]):
        perm = rng.permutation(tr)
        Xn = D["X"][perm] + rng.normal(0, 1, (len(perm), D["X"].shape[1])) * D["floor"]
        sup = 0.0
        for b in range(0, len(perm), HP["batch"]):
            ii = perm[b:b + HP["batch"]]
            th, _ = net(t(z(Xn[b:b + HP["batch"]])))
            loss = ((th - t(D["Y"][ii])) ** 2).mean(0).sum()
            opt.zero_grad()
            loss.backward()
            opt.step()
            sup += loss.item() * len(ii) / len(perm)
        v, _ = T.rmse_norm(predict(idx["val"]), D["Y"][idx["val"]])
        tc, tp = rmse_units(tr)
        vc, vp = rmse_units(idx["val"])
        for k, x in zip(("sup", "val_norm", "train_c", "train_phi", "val_c", "val_phi"), (sup, v, tc, tp, vc, vp)):
            rec[k].append(x)
        if stop_ep is None:                     # train_t79.py と同じ規則（止まったら固定）
            if v < best - 1e-6:
                best, best_ep = v, ep
                best_state = {k: x.clone() for k, x in net.state_dict().items()}
            elif ep - best_ep >= HP["patience"]:
                stop_ep = ep
    vn = np.array(rec["val_norm"])
    rec["val_min_all"] = dict(epoch=int(vn.argmin()), val_norm=float(vn.min()))
    net.load_state_dict(best_state)
    res = {}
    for s, ii in idx.items():
        th = predict(ii)
        pred = np.c_[th[:, 0] * cs, th[:, 1] * ps + p0]
        res[s] = dict(pred=pred.tolist(), names=D["names"][ii].tolist())
    out = dict(seed=seed, hp=HP, best_epoch=best_ep, stop_epoch=stop_ep, epochs_t79=stop_ep + 1, val_best=best,
               seconds=time.time() - t0, n_train=len(tr), n_val=len(idx["val"]), scales=list(D["scales"]),
               result=res, record=rec)
    json.dump(out, open(os.path.join(WS, OUT, f"curve_s{seed}.json"), "w"))
    return seed, best_ep, stop_ep, time.time() - t0


def train():
    os.makedirs(os.path.join(WS, OUT), exist_ok=True)
    t0 = time.time()
    with Pool(len(T.SEEDS)) as p:
        for s, bep, sep, sec in p.imap_unordered(train_one, T.SEEDS):
            print(f"seed {s}: 最良 {bep}・止まった {sep}（{sec:.0f} s）[{time.time() - t0:.0f} s]", flush=True)
    rep, ok = {}, True
    for s in T.SEEDS:
        new = json.load(open(os.path.join(WS, OUT, f"curve_s{s}.json")))
        old = json.load(open(os.path.join(WS, T79_RUNS, f"t78_i_s{s}.json")))
        assert new["result"]["test"]["names"] == old["result"]["test"]["names"]
        d = np.abs(np.array(new["result"]["test"]["pred"]) - np.array(old["result"]["test"]["pred"]))
        hist_old = np.array(old["hist"])
        n = len(hist_old)
        dv = np.abs(np.array(new["record"]["val_norm"][:n]) - hist_old[:, 2]).max()
        dsup = np.abs(np.array(new["record"]["sup"][:n]) - hist_old[:, 1]).max()
        rep[s] = dict(best_epoch=new["best_epoch"], t79_best_epoch=old["best_epoch"],
                      epochs=new["epochs_t79"], t79_epochs=old["epochs"],
                      max_diff_test_c_Pa=float(d[:, 0].max()), max_diff_test_phi_deg=float(d[:, 1].max()),
                      max_diff_val_norm_hist=float(dv), max_diff_sup_hist=float(dsup))
        same = (rep[s]["best_epoch"] == rep[s]["t79_best_epoch"] and rep[s]["epochs"] == rep[s]["t79_epochs"]
                and d.max() == 0.0)
        rep[s]["identical"] = bool(same)
        ok &= same
        print(s, rep[s])
    json.dump(rep, open(os.path.join(WS, OUT, "repro_t79.json"), "w"), indent=1)
    print("再現：", "差 0（一致）" if ok else "一致しない")
    if not ok:
        sys.exit(1)


# ---------------------------------------------------------------- 図
BLUE, BLUE_L, ORANGE, GRAY = "#257de0", "#9dc8f7", "#f47230", "#6b6b6b"
FS = 20          # 図の寸法 16 × 6.5 inch（16:9 スライドの幅いっぱいでほぼ等倍）で 18pt 以上


def load_curves():
    C = [json.load(open(os.path.join(WS, OUT, f"curve_s{s}.json"))) for s in T.SEEDS]
    A = {k: np.array([c["record"][k] for c in C]) for k in ("val_c", "val_phi", "train_c", "train_phi", "val_norm")}
    best = np.array([c["best_epoch"] for c in C])
    stop = np.array([c["stop_epoch"] for c in C])
    return C, A, best, stop


def setup_mpl():
    sys.path.insert(0, HERE)
    import jpfont
    jpfont.setup()
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": FS, "axes.labelsize": FS, "xtick.labelsize": FS - 2, "ytick.labelsize": FS - 2,
                         "legend.fontsize": FS - 2, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.color": "#e3e3e3", "grid.linewidth": 0.8, "axes.axisbelow": True,
                         "axes.edgecolor": "#888888", "savefig.dpi": 150})
    return plt


def panel_axes(ax, key, log, xmax):
    ax.set_xlabel("エポック")
    ax.set_ylabel("c の RMSE [kPa]" if key == "c" else "φ の RMSE [°]")
    if log:
        from matplotlib.ticker import FuncFormatter, LogLocator
        ax.set_yscale("log")
        fmt = FuncFormatter(lambda y, _: f"{y:g}")
        ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 3.0, 5.0)))
        ax.yaxis.set_major_formatter(fmt)
        ax.yaxis.set_minor_formatter(FuncFormatter(lambda y, _: ""))
    ax.set_xlim(0, xmax)


def stop_span(ax, stop):
    ax.axvspan(stop.min() + 1, stop.max() + 1, facecolor="none", edgecolor="#c8c8c8", hatch="//", lw=0, zorder=0,
               label="早期終了で止まったエポックの範囲（この後は記録のため学習を続けた）")


def fig1(plt, A, best, stop, log, xmax, path):
    E = np.arange(1, A["val_c"].shape[1] + 1)
    fig, axs = plt.subplots(1, 2, figsize=(16, 6.5))
    for ax, key in zip(axs, ("c", "phi")):
        v, trn = A[f"val_{key}"], A[f"train_{key}"]
        stop_span(ax, stop)
        for i in range(len(v)):
            n = stop[i] + 1
            ax.plot(E[:n], v[i, :n], color=BLUE_L, lw=1.0, label="検証（seed ごと）" if i == 0 else None)
            ax.plot(E[n - 1:], v[i, n - 1:], color=BLUE_L, lw=0.8, alpha=0.35)
        ax.plot(E, trn.mean(0), color=ORANGE, lw=2.5, ls="--", label="学習（5 seed の平均）")
        ax.plot(E, v.mean(0), color=BLUE, lw=3.0, label="検証（5 seed の平均）")
        ax.plot(best + 1, v[np.arange(len(v)), best], "o", ms=10, color=BLUE, mec="white", mew=2,
                label="最良のエポック（seed ごと）", zorder=5)
        panel_axes(ax, key, log, xmax)
        if not log:
            ax.set_ylim(0, None)
    h, l = axs[0].get_legend_handles_labels()
    order = [1, 3, 2, 4, 0]
    fig.legend([h[i] for i in order], [l[i] for i in order], loc="lower center", ncol=2, frameon=False,
               bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.2, 1, 1))
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


def fig2(plt, A, best, stop, log, xmax, path):
    E = np.arange(1, A["val_c"].shape[1] + 1)
    fig, axs = plt.subplots(1, 2, figsize=(16, 6.5))
    for ax, key in zip(axs, ("c", "phi")):
        v = A[f"val_{key}"].mean(0)
        stop_span(ax, stop)
        lo, hi = REF_BOUND[key]
        ax.axhspan(lo, hi, color="#d9d9d9", alpha=0.6, lw=0, label="同定可能性の下限の範囲（T77、5 点）")
        ax.axhline(REF_TEST[key], color=GRAY, lw=2, ls=":", label="テストの RMSE（T79、5 seed の平均の予測）")
        ax.plot(E, v, color=BLUE, lw=3.0, label="検証（5 seed の平均）")
        panel_axes(ax, key, log, xmax)
        if not log:
            ax.set_ylim(0, None)
    h, l = axs[0].get_legend_handles_labels()
    order = [3, 2, 1, 0]
    fig.legend([h[i] for i in order], [l[i] for i in order], loc="lower center", ncol=2, frameon=False,
               bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.2, 1, 1))
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


def plot():
    C, A, best, stop = load_curves()
    plt = setup_mpl()
    nmax = A["val_c"].shape[1]
    xcut = int(math.ceil((best.max() + 1) * 1.2 / 50.0) * 50)
    figs = []
    for xname, xmax in (("full", nmax), ("cut", xcut)):
        for log in (False, True):
            sfx = f"{xname}_{'log' if log else 'lin'}"
            p1 = os.path.join(WS, OUT, f"fig_t81_curve_{sfx}.png")
            p2 = os.path.join(WS, OUT, f"fig_t81_simple_{sfx}.png")
            fig1(plt, A, best, stop, log, xmax, p1)
            fig2(plt, A, best, stop, log, xmax, p2)
            figs += [p1, p2]
    # 表：エポック 1・10・50・100・最良（1 始まり）
    rows = []
    for lab, ee in (("1", [0] * 5), ("10", [9] * 5), ("50", [49] * 5), ("100", [99] * 5), ("最良", list(best))):
        vc = A["val_c"][np.arange(5), ee]
        vp = A["val_phi"][np.arange(5), ee]
        tc = A["train_c"][np.arange(5), ee]
        tp = A["train_phi"][np.arange(5), ee]
        rows.append((lab, vc, vp, tc, tp))
    ms = lambda x: f"{x.mean():.2f} ± {x.std(ddof=1):.2f}"   # noqa: E731
    L = ["# T81 (i) のエポックごとの誤差（5 seed）", "",
         f"最良のエポック（1 始まり）: {(best + 1).tolist()}、止まったエポック（1 始まり、= T79 の epochs）: {(stop + 1).tolist()}",
         f"横軸を切った版の上限: {xcut}（最良のエポックの最大 {best.max() + 1} の 1.2 倍を 50 で切り上げ）", "",
         "| エポック | 検証 c [kPa] | 検証 φ [°] | 学習 c [kPa] | 学習 φ [°] |", "|---|---|---|---|---|"]
    for lab, vc, vp, tc, tp in rows:
        L.append(f"| {lab} | {ms(vc)} | {ms(vp)} | {ms(tc)} | {ms(tp)} |")
    L += ["", "平均 ± 標準偏差（ddof=1）。学習の RMSE は雑音を足さない入力で求めた。", ""]
    # 止まった後
    last = nmax - 1
    L += ["## 最大エポックまで続けた場合（参考）", "",
          "| seed | 最良 | 検証 c・φ（最良） | 検証 c・φ（3000） | 学習 c・φ（3000） | 3000 までの検証の規格化した和の最小（エポック） |",
          "|---|---|---|---|---|---|"]
    for i, c in enumerate(C):
        b = best[i]
        L.append(f"| {i} | {b + 1} | {A['val_c'][i, b]:.2f}・{A['val_phi'][i, b]:.2f} | {A['val_c'][i, last]:.2f}・{A['val_phi'][i, last]:.2f}"
                 f" | {A['train_c'][i, last]:.2f}・{A['train_phi'][i, last]:.2f} | {c['record']['val_min_all']['val_norm']:.4f}（{c['record']['val_min_all']['epoch'] + 1}） vs 最良 {c['val_best']:.4f} |")
    # 最良のエポックの各 seed 単体の値と、5 seed 平均の予測の検証 RMSE
    preds = np.array([c["result"]["val"]["pred"] for c in C])
    D = T.load("t78")
    yv = D["y"][D["split"] == "val"]
    ens = preds.mean(0)
    r = np.sqrt(((ens - yv) ** 2).mean(0))
    L += ["", f"検証 30 本の 5 seed の平均の予測（最良の重み）の RMSE: c {r[0] / 1e3:.2f} kPa・φ {r[1]:.2f}°", ""]
    open(os.path.join(WS, OUT, "summary_t81.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    for f in figs:
        print(f)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["train", "plot"])
    a = ap.parse_args()
    {"train": train, "plot": plot}[a.mode]()
