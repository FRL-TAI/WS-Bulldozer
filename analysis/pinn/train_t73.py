"""
T73：ラベルつきの学習本数 N を減らしたときの (i)・(v′)・(v″) の学習。

置き場所: analysis/pinn/train_t73.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t73.py check    # 手順2：N = 240・seed 0〜4 の (i)・(v′)(λ 0.1) を T72 と比べる
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t73.py all      # 手順3：3 版 × 5 N × 10 seed × λ の候補
決定：notes の decisions/2026-12-14_データを減らしたときの物理の項の効きを確かめる.md

ネット・入力（区切り 1〜12 の 63 個）・雑音・早期終了・ハイパーパラメータは T67／T72 と同じ（train_t67.py・train_t72.py を import するだけで変えない）。
- ラベルつきの部分集合：seed ごとに default_rng(7000 + seed) で学習 240 本の並びを決め、先頭 N 本をラベルつきにする（N の間で入れ子）。
  N = 240 は T72 と同じ並び（学習 240 本の添字の昇順）にして、T72 を再現できるようにする。
- ラベルを使うもの：a_pen・b_pen（区切り 1〜10 の最小二乗）・σ_pen（F_pen の記録の標準偏差、T72 と同じ定義）をラベルつき N 本だけから求める。
- ラベルを使わないもの：入力の z 値の統計（学習 240 本すべて、T72 と同じ）。
- 版：
  (i)  ：教師あり項（ラベルつき N 本）だけ。
  (v′) ：教師あり項 ＋ λ_pen·L_pen。L_pen も同じミニバッチ（ラベルつき N 本）で計算する。
  (v″) ：教師あり項はラベルつき N 本のミニバッチ。L_pen は、ラベルつきのミニバッチごとに学習 240 本すべてから
         同じ大きさ（32 本、N < 32 では N 本ではなく 32 本）を別の乱数で引いたミニバッチで計算する。
         1 エポックの更新の回数と、ラベルつきの側の並び・雑音は (i)・(v′) と同じ（別の乱数 default_rng(9000 + seed) を使うため）。
- 初期値は torch.manual_seed(seed)、ラベルつきの側の並び・雑音は default_rng(1000 + seed)（T72 と同じ）。
出力：data/pinn/t73/runs/{版}_lp{λ}_N{N}_s{seed}.json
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
import train_t67 as T                            # noqa: E402
import train_t72 as T2                           # noqa: E402

WS = T.WS
OUT = "data/pinn/t73/runs"
NS = (240, 120, 60, 30, 15)
SEEDS = list(range(10))
LPENS = (0.1, 1)
HP = T2.HP

torch.set_default_dtype(torch.float64)


def labeled_order(tr, seed, n):
    """学習 240 本の添字 tr から、seed ごとのラベルつき N 本を返す（入れ子）。"""
    if n == len(tr):
        return tr.copy()
    return tr[np.random.default_rng(7000 + seed).permutation(len(tr))][:n]


def fit_coef(D, lab):
    c_kpa = D["Y"][lab, 0] * T.C_SCALE / 1e3
    cwd = (c_kpa[:, None] * D["w"][lab] * D["d"][lab])
    pen = D["pen"][lab]
    m = np.isfinite(cwd) & np.isfinite(pen)
    (a, b), *_ = np.linalg.lstsq(np.c_[cwd[m], np.ones(m.sum())], pen[m], rcond=None)
    return dict(a_pen=float(a), b_pen=float(b), sigma_pen=float(np.nanstd(pen)))


def run_tag(cfg):
    return f"{cfg['variant']}_lp{cfg['lpen']}_N{cfg['N']}_s{cfg['seed']}"


def train_one(cfg):
    variant, lpen, N, seed = cfg["variant"], cfg["lpen"], cfg["N"], cfg["seed"]
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    rng = np.random.default_rng(1000 + seed)
    rng_u = np.random.default_rng(9000 + seed)
    D = T2.load(12)
    t = lambda a: torch.as_tensor(a)            # noqa: E731
    idx = {s: np.where(D["split"] == s)[0] for s in ("train", "val", "test")}
    tr_all = idx["train"]
    lab = labeled_order(tr_all, seed, N)
    coef = fit_coef(D, lab)
    z = lambda X: (X - D["mu"]) / D["sd"]       # noqa: E731
    net = T.Net(D["X"].shape[1], 0, HP["hidden"])
    opt = torch.optim.Adam(net.parameters(), lr=HP["lr"], weight_decay=HP["wd"])
    best, best_ep, best_state, hist = math.inf, -1, None, []
    nx = D["X"].shape[1]

    def predict(ii):
        net.eval()
        with torch.no_grad():
            th, _ = net(t(z(D["X"][ii])))
        net.train()
        return th.numpy()

    t0 = time.time()
    for ep in range(HP["max_epochs"]):
        perm = rng.permutation(lab)
        Xn = D["X"][perm] + rng.normal(0, 1, (len(perm), nx)) * D["floor"]
        tot = dict(sup=0.0, pen=0.0)
        for b in range(0, len(perm), HP["batch"]):
            ii = perm[b:b + HP["batch"]]
            th, _ = net(t(z(Xn[b:b + HP["batch"]])))
            loss_sup = ((th - t(D["Y"][ii])) ** 2).mean(0).sum()
            if variant == "vpp":
                uu = rng_u.choice(tr_all, HP["batch"], replace=False)
                Xu = D["X"][uu] + rng_u.normal(0, 1, (len(uu), nx)) * D["floor"]
                thu, _ = net(t(z(Xu)))
                lp = T2.l_pen(thu[:, 0], t(D["d"][uu]), t(D["w"][uu]), t(D["pen"][uu]), coef)
            else:
                lp = T2.l_pen(th[:, 0], t(D["d"][ii]), t(D["w"][ii]), t(D["pen"][ii]), coef)
            loss = loss_sup + (lpen * lp if variant in ("vp", "vpp") else 0.0)
            opt.zero_grad()
            loss.backward()
            opt.step()
            wgt = len(ii) / len(perm)
            tot["sup"] += loss_sup.item() * wgt
            tot["pen"] += lp.item() * wgt
        pv = predict(idx["val"])
        v, _ = T.rmse_norm(pv, D["Y"][idx["val"]])
        hist.append([ep, tot["sup"], tot["pen"], 0.0, v])
        if v < best - 1e-6:
            best, best_ep = v, ep
            best_state = {k: x.clone() for k, x in net.state_dict().items()}
        elif ep - best_ep >= HP["patience"]:
            break
    net.load_state_dict(best_state)
    res = {}
    for s in ("val", "test"):
        ii = idx[s]
        th = predict(ii)
        tot_, parts = T.rmse_norm(th, D["Y"][ii])
        pred = np.c_[th[:, 0] * T.C_SCALE, th[:, 1] * T.PHI_SCALE + T.PHI0]
        bias = (pred - D["y"][ii]).mean(0)
        with torch.no_grad():
            lp_hat = T2.l_pen(t(th[:, 0]), t(D["d"][ii]), t(D["w"][ii]), t(D["pen"][ii]), coef).item()
        res[s] = dict(norm_sum=tot_, rmse_c_kPa=float(parts[0] * T.C_SCALE / 1e3), rmse_phi_deg=float(parts[1] * T.PHI_SCALE),
                      bias_c_kPa=float(bias[0] / 1e3), bias_phi_deg=float(bias[1]),
                      pred=pred.tolist(), names=D["names"][ii].tolist(), l_pen_hat=lp_hat)
    out = dict(cfg=cfg, hp=HP, coef=coef, labeled=D["names"][lab].tolist(), best_epoch=best_ep, epochs=len(hist),
               val_best=best, seconds=time.time() - t0, result=res, hist=hist)
    tag = run_tag(cfg)
    os.makedirs(os.path.join(WS, OUT), exist_ok=True)
    json.dump(out, open(os.path.join(WS, OUT, tag + ".json"), "w"))
    return tag, best, best_ep, res["test"]["rmse_c_kPa"], res["test"]["rmse_phi_deg"]


def check():
    """手順2：N = 240・seed 0〜4 の (i)・(v′)(λ 0.1) のテストの予測を T72 と比べる。"""
    D = T2.load(12)
    tr = np.where(D["split"] == "train")[0]
    c72 = json.load(open(os.path.join(WS, T2.COEF)))
    c73 = fit_coef(D, tr)
    print("係数（N = 240）：T73", {k: round(v, 6) for k, v in c73.items()}, " T72", {k: c72[k] for k in ("a_pen", "b_pen", "sigma_pen")})
    cfgs = [dict(variant="i", lpen=0, N=240, seed=s) for s in range(5)] + [dict(variant="vp", lpen=0.1, N=240, seed=s) for s in range(5)]
    with Pool(len(cfgs)) as p:
        p.map(train_one, cfgs)
    worst = 0.0
    for cfg in cfgs:
        a = json.load(open(os.path.join(WS, OUT, run_tag(cfg) + ".json")))
        tag72 = f"{cfg['variant']}_lp{cfg['lpen']}_nb12_s{cfg['seed']}"
        b = json.load(open(os.path.join(WS, T2.OUT, tag72 + ".json")))
        d = float(np.max(np.abs(np.array(a["result"]["test"]["pred"]) - np.array(b["result"]["test"]["pred"]))))
        worst = max(worst, d)
        print(f"{run_tag(cfg)} vs {tag72}: テストの予測の最大の差 {d:.3e}、エポック {a['best_epoch']} / {b['best_epoch']}")
    print(f"最大の差 {worst:.3e}")
    return worst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["check", "all"])
    ap.add_argument("--procs", type=int, default=22)
    a = ap.parse_args()
    if a.mode == "check":
        check()
        return
    cfgs = [dict(variant="i", lpen=0, N=n, seed=s) for n in NS for s in SEEDS]
    cfgs += [dict(variant=v, lpen=lp, N=n, seed=s) for v in ("vp", "vpp") for lp in LPENS for n in NS for s in SEEDS]
    cfgs.sort(key=lambda c: -c["N"] if c["variant"] != "vpp" else -240)   # 重い順におおよそ並べる
    t0 = time.time()
    with Pool(min(a.procs, len(cfgs))) as p:
        for tag, best, bep, rc, rp in p.imap_unordered(train_one, cfgs):
            print(f"{tag}: 検証 {best:.4f}（エポック {bep}）、テスト c {rc:.3f} kPa・φ {rp:.3f}°  [{time.time() - t0:.0f} s]", flush=True)
    print(f"合計 {len(cfgs)} 本、{time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
