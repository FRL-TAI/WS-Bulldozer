"""
T67 手順4・5：PINN の第一版 (i)・(ii)・(iii) の学習と評価。

置き場所: analysis/pinn/train_t67.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t67.py grid          # λ の選択（全設定 × 5 seed）
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t67.py exclude --variant iii --lfee 1 --lr 0.1
                                                                               # 4 cm 超えの 4 本を学習から除く
決定：notes の decisions/2026-12-13_PINNの損失の形と第一版の比較.md、decisions/2026-12-13_FEEの向きの扱いとT67の再開.md

入力：区切り 1〜12 × (lift・tilt・drive・depth・speed) の 60 個＋地形3成分 = 63 個。学習 240 本の平均・標準偏差で z 値にする。
雑音：毎エポック、noise_floor.json の下限（生の単位）を標準偏差とする独立な正規の雑音を入力に足す（z 値にする前）。検証・テストは雑音なし。
ネット：63 → 64 → 64（tanh）→ 出力。(c, φ) は sigmoid で 0〜1（c/30 kPa、(φ − 25°)/25°）に写す。(iii) は F^r の 24 出力を足す。
損失（規格化した単位）：
  教師あり：mean((ĉ_n − c_n)²) + mean((φ̂_n − φ_n)²)（同じ重み）
  (ii)：+ λ_FEE · mean_k((F_FEE,x(ĉ, φ̂, 幾何_k) − F_x,k)² / σ_x²)
  (iii)：+ λ_FEE · [mean_k((F_FEE,x + σ_x·r_x,k − F_x,k)²/σ_x²) + mean_k((σ_z·r_z,k − F_z,k)²/σ_z²)] / 2 + λ_r · mean_k(r_x,k²)
    （−F_z の予測は F^r の z 成分だけ。L2 の罰則は F^r_x だけ）
  σ_x・σ_z：学習 240 本の区切り 1〜12 の −F_x・−F_z の標準偏差。FEE の幾何（深さ・α・V・w）は記録の値（雑音なし）。
学習：Adam（学習率 1e-3、重み減衰 1e-4）、ミニバッチ 32、最大 3000 エポック、検証の (c, φ) の規格化した RMSE の和で早期終了（200 エポック）。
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
import fee as F                                  # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
DS = "data/pinn/t67/dataset_fee.npz"
NOISE = "data/pinn/t66/noise_floor.json"
OUT = "data/pinn/t67/runs"
BINS = slice(1, 13)
SEEDS = [0, 1, 2, 3, 4]
C_SCALE, PHI0, PHI_SCALE = 30e3, 25.0, 25.0
HP = dict(lr=1e-3, wd=1e-4, batch=32, max_epochs=3000, patience=200, hidden=64)

torch.set_default_dtype(torch.float64)


def load(exclude_dev=False):
    ds = dict(np.load(os.path.join(WS, DS)))
    nf = json.load(open(os.path.join(WS, NOISE)))
    cols = [str(x) for x in ds["seq_cols"]]
    inc = [cols.index(c) for c in ("lift", "tilt", "drive", "depth", "speed")]
    seq = ds["seq"][:, BINS, :][:, :, inc]                       # (N, 12, 5)
    X = np.concatenate([seq.reshape(len(seq), -1), ds["terr"]], 1)   # (N, 63)
    floor = np.concatenate([np.tile([nf["seq"][c]["floor"] for c in ("lift", "tilt", "drive", "depth", "speed")], 12),
                            [nf["terr"][str(c)]["floor"] for c in ds["terr_cols"]]])
    Y = np.c_[ds["y"][:, 0] / C_SCALE, (ds["y"][:, 1] - PHI0) / PHI_SCALE]
    fx, fz = (x.numpy() for x in F.forces_from_npz(ds))
    g = F.geom_from_npz(ds)
    split = ds["split"].astype(str)
    if exclude_dev:
        split = np.where(ds["dev_over_4cm"] & (split == "train"), "excluded", split)
    tr = split == "train"
    mu, sd = X[tr].mean(0), X[tr].std(0)
    sd = np.where(sd > 0, sd, 1.0)
    sx, sz = fx[tr].std(), fz[tr].std()
    return dict(X=X, floor=floor, Y=Y, fx=fx, fz=fz, g={k: v.numpy() for k, v in g.items()}, split=split, mu=mu, sd=sd,
                sx=sx, sz=sz, y=ds["y"], names=ds["episode_name"].astype(str))


class Net(torch.nn.Module):
    def __init__(self, n_in, n_res, h):
        super().__init__()
        self.body = torch.nn.Sequential(torch.nn.Linear(n_in, h), torch.nn.Tanh(), torch.nn.Linear(h, h), torch.nn.Tanh())
        self.head = torch.nn.Linear(h, 2 + n_res)
        self.n_res = n_res

    def forward(self, x):
        o = self.head(self.body(x))
        return torch.sigmoid(o[:, :2]), o[:, 2:]


def fee_x(theta, g):
    """theta：(B, 2) の規格化した (c, φ)。返り値 (B, 12) の FEE の −F_x [kN]"""
    c = theta[:, 0:1] * C_SCALE
    ph = theta[:, 1:2] * PHI_SCALE + PHI0
    hx, _ = F.fee(g["d"], g["alpha"], g["V"], c, ph, g["w"])
    return hx


def rmse_norm(pred, Y):
    e = pred - Y
    r = np.sqrt((e ** 2).mean(0))
    return float(r.sum()), r


def train_one(cfg):
    variant, lfee, lr_, seed, exclude = cfg["variant"], cfg["lfee"], cfg["lr"], cfg["seed"], cfg.get("exclude", False)
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    rng = np.random.default_rng(1000 + seed)
    D = load(exclude)
    t = lambda a: torch.as_tensor(a)            # noqa: E731
    idx = {s: np.where(D["split"] == s)[0] for s in ("train", "val", "test")}
    z = lambda X: (X - D["mu"]) / D["sd"]       # noqa: E731
    n_res = 24 if variant == "iii" else 0
    net = Net(D["X"].shape[1], n_res, HP["hidden"])
    opt = torch.optim.Adam(net.parameters(), lr=HP["lr"], weight_decay=HP["wd"])
    use_fee = variant in ("ii", "iii") and lfee > 0
    best, best_ep, best_state, hist = math.inf, -1, None, []
    tr = idx["train"]

    def predict(ii):
        net.eval()
        with torch.no_grad():
            th, r = net(t(z(D["X"][ii])))
        net.train()
        return th.numpy(), r.numpy()

    t0 = time.time()
    for ep in range(HP["max_epochs"]):
        perm = rng.permutation(tr)
        Xn = D["X"][perm] + rng.normal(0, 1, (len(perm), D["X"].shape[1])) * D["floor"]
        tot = dict(sup=0.0, fee=0.0, reg=0.0)
        for b in range(0, len(perm), HP["batch"]):
            ii = perm[b:b + HP["batch"]]
            xb = t(z(Xn[b:b + HP["batch"]]))
            th, r = net(xb)
            loss_sup = ((th - t(D["Y"][ii])) ** 2).mean(0).sum()
            loss = loss_sup
            lf = lreg = torch.zeros(())
            if use_fee:
                g = {k: t(v[ii]) for k, v in D["g"].items()}
                hx = fee_x(th, g)
                fxn = t(D["fx"][ii]) / D["sx"]
                if variant == "ii":
                    lf = ((hx / D["sx"] - fxn) ** 2).mean()
                else:
                    rx, rz = r[:, :12], r[:, 12:]
                    lf = 0.5 * (((hx / D["sx"] + rx - fxn) ** 2).mean() + ((rz - t(D["fz"][ii]) / D["sz"]) ** 2).mean())
                    lreg = (rx ** 2).mean()
                loss = loss + lfee * lf + lr_ * lreg
            opt.zero_grad()
            loss.backward()
            opt.step()
            w = len(ii) / len(perm)
            tot["sup"] += loss_sup.item() * w
            tot["fee"] += lf.item() * w
            tot["reg"] += lreg.item() * w
        pv, _ = predict(idx["val"])
        v, _ = rmse_norm(pv, D["Y"][idx["val"]])
        hist.append([ep, tot["sup"], tot["fee"], tot["reg"], v])
        if v < best - 1e-6:
            best, best_ep = v, ep
            best_state = {k: x.clone() for k, x in net.state_dict().items()}
        elif ep - best_ep >= HP["patience"]:
            break
    net.load_state_dict(best_state)
    res = {}
    for s, ii in idx.items():
        th, r = predict(ii)
        tot_, parts = rmse_norm(th, D["Y"][ii])
        pred = np.c_[th[:, 0] * C_SCALE, th[:, 1] * PHI_SCALE + PHI0]
        res[s] = dict(norm_sum=tot_, rmse_c_kPa=float(parts[0] * C_SCALE / 1e3), rmse_phi_deg=float(parts[1] * PHI_SCALE),
                      pred=pred.tolist(), names=D["names"][ii].tolist())
        if variant == "iii" and s == "test":
            rx = r[:, :12] * D["sx"]
            res[s]["res_x_ratio"] = float(np.linalg.norm(rx) / np.linalg.norm(D["fx"][ii]))
            res[s]["res_x_ratio_ep_median"] = float(np.median(np.linalg.norm(rx, axis=1) / np.linalg.norm(D["fx"][ii], axis=1)))
    # 雑音を足したテスト（参考。10 回の平均）
    rr = []
    rng2 = np.random.default_rng(99)
    for _ in range(10):
        Xn = D["X"][idx["test"]] + rng2.normal(0, 1, (len(idx["test"]), D["X"].shape[1])) * D["floor"]
        net.eval()
        with torch.no_grad():
            th, _ = net(t(z(Xn)))
        rr.append(rmse_norm(th.numpy(), D["Y"][idx["test"]])[1])
    rr = np.mean(rr, 0)
    res["test_noisy"] = dict(rmse_c_kPa=float(rr[0] * C_SCALE / 1e3), rmse_phi_deg=float(rr[1] * PHI_SCALE))
    out = dict(cfg=cfg, hp=HP, best_epoch=best_ep, epochs=len(hist), val_first=hist[0][4], val_best=best,
               seconds=time.time() - t0, sx=D["sx"], sz=D["sz"], n_train=len(tr), result=res, hist=hist)
    tag = run_tag(cfg)
    os.makedirs(os.path.join(WS, OUT), exist_ok=True)
    json.dump(out, open(os.path.join(WS, OUT, tag + ".json"), "w"))
    return tag, best, best_ep, res["test"]["rmse_c_kPa"], res["test"]["rmse_phi_deg"]


def run_tag(cfg):
    return f"{cfg['variant']}_lf{cfg['lfee']}_lr{cfg['lr']}_s{cfg['seed']}" + ("_excl" if cfg.get("exclude") else "")


def grid_cfgs():
    cfgs = [dict(variant="i", lfee=0, lr=0, seed=s) for s in SEEDS]
    cfgs += [dict(variant="ii", lfee=lf, lr=0, seed=s) for lf in (0.1, 1) for s in SEEDS]
    cfgs += [dict(variant="iii", lfee=lf, lr=lr_, seed=s) for lf in (0.1, 1) for lr_ in (0.1, 1) for s in SEEDS]
    return cfgs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["grid", "exclude"])
    ap.add_argument("--variant")
    ap.add_argument("--lfee", type=float)
    ap.add_argument("--lr", type=float)
    ap.add_argument("--procs", type=int, default=20)
    a = ap.parse_args()
    if a.mode == "grid":
        cfgs = grid_cfgs()
    else:
        lf = a.lfee if a.variant != "i" else 0
        lr_ = a.lr if a.variant == "iii" else 0
        lf = int(lf) if float(lf).is_integer() and lf in (0, 1) else lf
        lr_ = int(lr_) if float(lr_).is_integer() and lr_ in (0, 1) else lr_
        cfgs = [dict(variant=a.variant, lfee=lf, lr=lr_, seed=s, exclude=True) for s in SEEDS]
    t0 = time.time()
    with Pool(min(a.procs, len(cfgs))) as p:
        for tag, best, bep, rc, rp in p.imap_unordered(train_one, cfgs):
            print(f"{tag}: 検証 {best:.4f}（エポック {bep}）、テスト c {rc:.3f} kPa・φ {rp:.3f}°  [{time.time() - t0:.0f} s]", flush=True)


if __name__ == "__main__":
    main()
