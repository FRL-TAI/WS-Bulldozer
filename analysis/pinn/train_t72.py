"""
T72 手順3・4：記録の F_pen を物理の項の教師にした PINN (v′) の学習と、区切り 11・12 を除いた (i)・(v′) の学習。

置き場所: analysis/pinn/train_t72.py
使い方（WSL 側の仮想環境。ワークスペース直下で。先に check_pen_t72.py）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t72.py grid                 # (v′) の λ_pen ∈ {0.1, 1} × 5 seed（入力は区切り 1〜12）
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t72.py bins10 --lpen 0.1    # 入力を区切り 1〜10 にした (i) と (v′) × 5 seed
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t72.py i12                  # (i)（区切り 1〜12）をこのスクリプトで回し直す（T67 の再現の確かめと、(i) の L_pen）
決定：notes の decisions/2026-12-14_T71の未解決の扱いとF_penの記録を物理の項の教師にする.md

ネット・入力・雑音・分け方・早期終了・seed・ハイパーパラメータは T67（train_t67.py）と同じ。train_t67.py は import するだけで変えない。
  入力：区切り 1〜nb × (lift・tilt・drive・depth・speed) ＋ 地形3成分（nb = 12 で 63 個、nb = 10 で 53 個）。
損失（規格化した単位）：
  教師あり：mean((ĉ_n − c_n)²) + mean((φ̂_n − φ_n)²)
  (v′)：+ λ_pen · L_pen、L_pen = mean_{本, 区切り 1〜10}[(F_pen,記録 − (a_pen·ĉ·w·d + b_pen))/σ_pen]²
    a_pen・b_pen・σ_pen は data/pinn/t72/pen_coef.json（学習 240 本の区切り 1〜10 で当てはめ、学習の間は固定）。
    d は区切りごとの刃先の深さの記録（雑音なし）、w は排土板の幅。ĉ だけが L_pen から勾配を受ける。F^r は置かない。
    記録の F_pen（data/pinn/t70/components.npz）は学習の損失にだけ使い、ネットの入力には入れない。
評価：T67 と同じ（テスト・検証の RMSE、雑音を足したテスト）に加え、推定した ĉ での L_pen（テスト、(i) にも出す）。
出力：data/pinn/t72/runs/*.json（hist の列は [エポック, 教師あり, L_pen, 0, 検証の規格化した和]、T67 と同じ並び）。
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
import train_t67 as T                            # noqa: E402

WS = T.WS
OUT = "data/pinn/t72/runs"
COMP = "data/pinn/t70/components.npz"
COEF = "data/pinn/t72/pen_coef.json"
NPEN = 10                                        # L_pen の区切り 1〜10
CH = ("lift", "tilt", "drive", "depth", "speed")
HP = T.HP

torch.set_default_dtype(torch.float64)


def load(nb=12):
    ds = dict(np.load(os.path.join(WS, T.DS)))
    nf = json.load(open(os.path.join(WS, T.NOISE)))
    cols = [str(x) for x in ds["seq_cols"]]
    inc = [cols.index(c) for c in CH]
    seq = ds["seq"][:, 1:1 + nb, :][:, :, inc]
    X = np.concatenate([seq.reshape(len(seq), -1), ds["terr"]], 1)
    floor = np.concatenate([np.tile([nf["seq"][c]["floor"] for c in CH], nb), [nf["terr"][str(c)]["floor"] for c in ds["terr_cols"]]])
    Y = np.c_[ds["y"][:, 0] / T.C_SCALE, (ds["y"][:, 1] - T.PHI0) / T.PHI_SCALE]
    g = F.geom_from_npz(ds)
    comp = np.load(os.path.join(WS, COMP))
    assert (comp["names"] == ds["episode_name"]).all()
    coef = json.load(open(os.path.join(WS, COEF)))
    split = ds["split"].astype(str)
    tr = split == "train"
    mu, sd = X[tr].mean(0), X[tr].std(0)
    sd = np.where(sd > 0, sd, 1.0)
    return dict(X=X, floor=floor, Y=Y, split=split, mu=mu, sd=sd, y=ds["y"], names=ds["episode_name"].astype(str),
                d=g["d"].numpy()[:, :NPEN], w=g["w"].numpy()[:, :NPEN], pen=comp["pen_x"][:, 1:1 + NPEN], coef=coef)


def pen_hat(thc, d, w, coef):
    """thc：(B,) の規格化した ĉ。返り値 (B, 10) の a_pen·ĉ·w·d + b_pen [kN]"""
    return coef["a_pen"] * (thc[:, None] * T.C_SCALE / 1e3) * w * d + coef["b_pen"]


def l_pen(thc, d, w, pen, coef):
    return (((pen - pen_hat(thc, d, w, coef)) / coef["sigma_pen"]) ** 2).mean()


def run_tag(cfg):
    return f"{cfg['variant']}_lp{cfg['lpen']}_nb{cfg['nb']}_s{cfg['seed']}"


def train_one(cfg):
    variant, lpen, nb, seed = cfg["variant"], cfg["lpen"], cfg["nb"], cfg["seed"]
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    rng = np.random.default_rng(1000 + seed)
    D = load(nb)
    t = lambda a: torch.as_tensor(a)            # noqa: E731
    idx = {s: np.where(D["split"] == s)[0] for s in ("train", "val", "test")}
    z = lambda X: (X - D["mu"]) / D["sd"]       # noqa: E731
    net = T.Net(D["X"].shape[1], 0, HP["hidden"])
    opt = torch.optim.Adam(net.parameters(), lr=HP["lr"], weight_decay=HP["wd"])
    use_pen = variant == "vp" and lpen > 0
    best, best_ep, best_state, hist = math.inf, -1, None, []
    tr = idx["train"]

    def predict(ii):
        net.eval()
        with torch.no_grad():
            th, _ = net(t(z(D["X"][ii])))
        net.train()
        return th.numpy()

    t0 = time.time()
    for ep in range(HP["max_epochs"]):
        perm = rng.permutation(tr)
        Xn = D["X"][perm] + rng.normal(0, 1, (len(perm), D["X"].shape[1])) * D["floor"]
        tot = dict(sup=0.0, pen=0.0)
        for b in range(0, len(perm), HP["batch"]):
            ii = perm[b:b + HP["batch"]]
            th, _ = net(t(z(Xn[b:b + HP["batch"]])))
            loss_sup = ((th - t(D["Y"][ii])) ** 2).mean(0).sum()
            lp = l_pen(th[:, 0], t(D["d"][ii]), t(D["w"][ii]), t(D["pen"][ii]), D["coef"])
            loss = loss_sup + (lpen * lp if use_pen else 0.0)
            opt.zero_grad()
            loss.backward()
            opt.step()
            wgt = len(ii) / len(perm)
            tot["sup"] += loss_sup.item() * wgt
            tot["pen"] += lp.item() * wgt          # (i) でも参考に記録する（勾配には入れない）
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
    for s, ii in idx.items():
        th = predict(ii)
        tot_, parts = T.rmse_norm(th, D["Y"][ii])
        pred = np.c_[th[:, 0] * T.C_SCALE, th[:, 1] * T.PHI_SCALE + T.PHI0]
        with torch.no_grad():
            lp_hat = l_pen(t(th[:, 0]), t(D["d"][ii]), t(D["w"][ii]), t(D["pen"][ii]), D["coef"]).item()
            lp_true = l_pen(t(D["Y"][ii, 0]), t(D["d"][ii]), t(D["w"][ii]), t(D["pen"][ii]), D["coef"]).item()
        res[s] = dict(norm_sum=tot_, rmse_c_kPa=float(parts[0] * T.C_SCALE / 1e3), rmse_phi_deg=float(parts[1] * T.PHI_SCALE),
                      pred=pred.tolist(), names=D["names"][ii].tolist(), l_pen_hat=lp_hat, l_pen_true=lp_true)
    rr = []
    rng2 = np.random.default_rng(99)
    for _ in range(10):
        Xn = D["X"][idx["test"]] + rng2.normal(0, 1, (len(idx["test"]), D["X"].shape[1])) * D["floor"]
        net.eval()
        with torch.no_grad():
            th, _ = net(t(z(Xn)))
        rr.append(T.rmse_norm(th.numpy(), D["Y"][idx["test"]])[1])
    rr = np.mean(rr, 0)
    res["test_noisy"] = dict(rmse_c_kPa=float(rr[0] * T.C_SCALE / 1e3), rmse_phi_deg=float(rr[1] * T.PHI_SCALE))
    out = dict(cfg=cfg, hp=HP, coef=D["coef"], best_epoch=best_ep, epochs=len(hist), val_first=hist[0][4], val_best=best,
               seconds=time.time() - t0, n_in=int(D["X"].shape[1]), n_train=len(tr), result=res, hist=hist)
    tag = run_tag(cfg)
    os.makedirs(os.path.join(WS, OUT), exist_ok=True)
    json.dump(out, open(os.path.join(WS, OUT, tag + ".json"), "w"))
    return tag, best, best_ep, res["test"]["rmse_c_kPa"], res["test"]["rmse_phi_deg"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["grid", "bins10", "i12"])
    ap.add_argument("--lpen", type=float)
    ap.add_argument("--procs", type=int, default=20)
    a = ap.parse_args()
    if a.mode == "grid":
        cfgs = [dict(variant="vp", lpen=lp, nb=12, seed=s) for lp in (0.1, 1) for s in T.SEEDS]
    elif a.mode == "i12":
        cfgs = [dict(variant="i", lpen=0, nb=12, seed=s) for s in T.SEEDS]
    else:
        lp = int(a.lpen) if float(a.lpen).is_integer() else a.lpen
        cfgs = [dict(variant="i", lpen=0, nb=10, seed=s) for s in T.SEEDS] + [dict(variant="vp", lpen=lp, nb=10, seed=s) for s in T.SEEDS]
    t0 = time.time()
    with Pool(min(a.procs, len(cfgs))) as p:
        for tag, best, bep, rc, rp in p.imap_unordered(train_one, cfgs):
            print(f"{tag}: 検証 {best:.4f}（エポック {bep}）、テスト c {rc:.3f} kPa・φ {rp:.3f}°  [{time.time() - t0:.0f} s]", flush=True)


if __name__ == "__main__":
    main()
