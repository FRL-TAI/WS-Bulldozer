"""
T79：(i)（データ損失だけの NN、T67 と同じ入力・構造・学習の設定）を新しい範囲のデータ（data/pinn/t78）で学習する。

置き場所: analysis/pinn/train_t79.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t79.py repro        # T66 のデータで T67 の (i) を再現するか（差 0 を確かめる）
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t79.py main         # 本番：t78 の 5 seed（+ 4 cm 超えを除く版、T66 の範囲内を足す版）
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t79.py export       # main の seed 0〜4 の重みを推論のフォルダに書き出す
決定：notes の decisions/2026-12-15_新しい範囲で同定可能性の検証・学習データ・推論のノードを作り直す.md

train_t67.py の variant i と同じ：
  入力：区切り 1〜12 × (lift・tilt・drive・depth・speed) の 60 個＋地形3成分 = 63 個。学習の本の平均・標準偏差で z 値にする。
  雑音：毎エポック、noise_floor.json の下限（生の単位）を標準偏差とする正規の雑音を入力に足す（z 値にする前）。
  ネット：63 → 64 → 64（tanh）→ 2、sigmoid で 0〜1 に写す。損失は規格化した (c, φ) の二乗誤差の和。
  学習：Adam（1e-3、重み減衰 1e-4）、ミニバッチ 32、最大 3000 エポック、検証の規格化した RMSE の和で早期終了（200 エポック）。
違うのは出力の写し方だけ：t78 は c = s0·10 kPa、φ = 25 + s1·20°（新しい範囲）。t66 は T67 と同じ 30 kPa・25〜50°。
乱数の使い方（torch.manual_seed(seed)、np.random.default_rng(1000 + seed)、呼ぶ順）は train_t67.py と同じ。
"""
import argparse
import csv
import json
import math
import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
NOISE = "data/pinn/t66/noise_floor.json"
OUT = "data/pinn/t79"
BINS = slice(1, 13)
SEEDS = [0, 1, 2, 3, 4]
SEQ_IN = ("lift", "tilt", "drive", "depth", "speed")
SCALES = {"t66": (30e3, 25.0, 25.0), "t78": (10e3, 25.0, 20.0)}   # c_scale [Pa]、phi0・phi_scale [deg]
HP = dict(lr=1e-3, wd=1e-4, batch=32, max_epochs=3000, patience=200, hidden=64)

torch.set_default_dtype(torch.float64)


def inputs(ds):
    cols = [str(x) for x in ds["seq_cols"]]
    inc = [cols.index(c) for c in SEQ_IN]
    seq = ds["seq"][:, BINS, :][:, :, inc]
    return np.concatenate([seq.reshape(len(seq), -1), ds["terr"]], 1)


def load(set_name="t78", exclude_dev=False, add_t66=False):
    ds = dict(np.load(os.path.join(WS, f"data/pinn/{set_name}/dataset.npz")))
    nf = json.load(open(os.path.join(WS, NOISE)))
    X = inputs(ds)
    floor = np.concatenate([np.tile([nf["seq"][c]["floor"] for c in SEQ_IN], 12),
                            [nf["terr"][str(c)]["floor"] for c in ds["terr_cols"]]])
    y = ds["y"].astype(float)
    names = ds["episode_name"].astype(str)
    split = ds["split"].astype(str)
    dev = ds["dev_over_4cm"].astype(bool)
    if exclude_dev:
        split = np.where(dev & (split == "train"), "excluded", split)
    if add_t66:
        # T66 の記録のうち新しい範囲に入る 79 本（check_t78.py の t66_in_range.csv）を学習に足す（T78 のテストとは別の土）
        t66 = dict(np.load(os.path.join(WS, "data/pinn/t66/dataset.npz")))
        keep = set(r["episode_name"] for r in csv.DictReader(open(os.path.join(WS, "data/pinn/t78/t66_in_range.csv"))))
        m = np.isin(t66["episode_name"].astype(str), list(keep))
        assert m.sum() == len(keep)
        X = np.concatenate([X, inputs(t66)[m]])
        y = np.concatenate([y, t66["y"][m]])
        names = np.concatenate([names, t66["episode_name"].astype(str)[m]])
        split = np.concatenate([split, np.full(m.sum(), "train")])
        dev = np.concatenate([dev, t66["dev_over_4cm"][m]])
    cs, p0, ps = SCALES[set_name]
    Y = np.c_[y[:, 0] / cs, (y[:, 1] - p0) / ps]
    tr = split == "train"
    mu, sd = X[tr].mean(0), X[tr].std(0)
    sd = np.where(sd > 0, sd, 1.0)
    return dict(X=X, floor=floor, Y=Y, y=y, split=split, mu=mu, sd=sd, names=names, dev=dev, scales=(cs, p0, ps))


class Net(torch.nn.Module):
    def __init__(self, n_in, n_res, h):
        super().__init__()
        self.body = torch.nn.Sequential(torch.nn.Linear(n_in, h), torch.nn.Tanh(), torch.nn.Linear(h, h), torch.nn.Tanh())
        self.head = torch.nn.Linear(h, 2 + n_res)
        self.n_res = n_res

    def forward(self, x):
        o = self.head(self.body(x))
        return torch.sigmoid(o[:, :2]), o[:, 2:]


def rmse_norm(pred, Y):
    r = np.sqrt(((pred - Y) ** 2).mean(0))
    return float(r.sum()), r


def run_tag(cfg):
    return f"{cfg['set']}_i_s{cfg['seed']}" + ("_excl" if cfg.get("exclude") else "") + ("_add66" if cfg.get("add_t66") else "")


def train_one(cfg):
    seed = cfg["seed"]
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    rng = np.random.default_rng(1000 + seed)
    D = load(cfg["set"], cfg.get("exclude", False), cfg.get("add_t66", False))
    cs, p0, ps = D["scales"]
    t = lambda a: torch.as_tensor(a)            # noqa: E731
    idx = {s: np.where(D["split"] == s)[0] for s in ("train", "val", "test")}
    z = lambda X: (X - D["mu"]) / D["sd"]       # noqa: E731
    net = Net(D["X"].shape[1], 0, HP["hidden"])
    opt = torch.optim.Adam(net.parameters(), lr=HP["lr"], weight_decay=HP["wd"])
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
        sup = 0.0
        for b in range(0, len(perm), HP["batch"]):
            ii = perm[b:b + HP["batch"]]
            th, _ = net(t(z(Xn[b:b + HP["batch"]])))
            loss = ((th - t(D["Y"][ii])) ** 2).mean(0).sum()
            opt.zero_grad()
            loss.backward()
            opt.step()
            sup += loss.item() * len(ii) / len(perm)
        v, _ = rmse_norm(predict(idx["val"]), D["Y"][idx["val"]])
        hist.append([ep, sup, v])
        if v < best - 1e-6:
            best, best_ep = v, ep
            best_state = {k: x.clone() for k, x in net.state_dict().items()}
        elif ep - best_ep >= HP["patience"]:
            break
    net.load_state_dict(best_state)
    res = {}
    for s, ii in idx.items():
        th = predict(ii)
        pred = np.c_[th[:, 0] * cs, th[:, 1] * ps + p0]
        res[s] = dict(pred=pred.tolist(), names=D["names"][ii].tolist())
    weights = {k: v.detach().numpy().tolist() for k, v in net.state_dict().items()}
    out = dict(cfg=cfg, hp=HP, best_epoch=best_ep, epochs=len(hist), val_best=best, seconds=time.time() - t0,
               n_train=len(tr), mu=D["mu"].tolist(), sd=D["sd"].tolist(), scales=list(D["scales"]),
               result=res, hist=hist, weights=weights)
    os.makedirs(os.path.join(WS, OUT, "runs"), exist_ok=True)
    json.dump(out, open(os.path.join(WS, OUT, "runs", run_tag(cfg) + ".json"), "w"))
    return run_tag(cfg), best, best_ep


def run(cfgs, procs=15):
    t0 = time.time()
    with Pool(min(procs, len(cfgs))) as p:
        for tag, best, bep in p.imap_unordered(train_one, cfgs):
            print(f"{tag}: 検証 {best:.4f}（エポック {bep}）[{time.time() - t0:.0f} s]", flush=True)


def repro():
    """T66 のデータで T67 の (i) の 5 seed を回し、data/pinn/t67/runs/i_lf0_lr0_s*.json のテストの予測と比べる"""
    run([dict(set="t66", seed=s) for s in SEEDS])
    rep = {}
    for s in SEEDS:
        new = json.load(open(os.path.join(WS, OUT, "runs", f"t66_i_s{s}.json")))
        old = json.load(open(os.path.join(WS, "data/pinn/t67/runs", f"i_lf0_lr0_s{s}.json")))
        assert new["result"]["test"]["names"] == old["result"]["test"]["names"]
        d = np.abs(np.array(new["result"]["test"]["pred"]) - np.array(old["result"]["test"]["pred"]))
        rep[s] = dict(best_epoch=new["best_epoch"], t67_best_epoch=old["best_epoch"],
                      max_diff_c_Pa=float(d[:, 0].max()), max_diff_phi_deg=float(d[:, 1].max()))
        print(s, rep[s])
    json.dump(rep, open(os.path.join(WS, OUT, "repro_t67.json"), "w"), indent=1)


def main_runs():
    cfgs = [dict(set="t78", seed=s) for s in SEEDS]
    cfgs += [dict(set="t78", seed=s, exclude=True) for s in SEEDS]
    cfgs += [dict(set="t78", seed=s, add_t66=True) for s in SEEDS]
    run(cfgs)


def export():
    """main の t78_i_s0〜4 を推論のフォルダ（data/pinn/t79/model_i/）に書き出す。形は T76 の model_i.npz と同じ"""
    sys.path.insert(0, os.path.join(WS, "src", "bull_ope"))
    from bull_ope.estimation.features import INPUT_NAMES   # noqa: E402
    from bull_ope.estimation.model import Estimator   # noqa: E402
    runs = [json.load(open(os.path.join(WS, OUT, "runs", f"t78_i_s{s}.json"))) for s in SEEDS]
    mu, sd = np.array(runs[0]["mu"]), np.array(runs[0]["sd"])
    cs, p0, ps = runs[0]["scales"]
    arrays = dict(mu=mu, sd=sd, seeds=np.array(SEEDS), input_names=np.array(INPUT_NAMES), c_scale=cs, phi0=p0, phi_scale=ps)
    for s, r in zip(SEEDS, runs):
        w = {k: np.array(v) for k, v in r["weights"].items()}
        arrays.update({f"W1_{s}": w["body.0.weight"], f"b1_{s}": w["body.0.bias"], f"W2_{s}": w["body.2.weight"],
                       f"b2_{s}": w["body.2.bias"], f"W3_{s}": w["head.weight"], f"b3_{s}": w["head.bias"]})
    d = os.path.join(WS, OUT, "model_i")
    os.makedirs(d, exist_ok=True)
    np.savez(os.path.join(d, "model_i.npz"), **arrays)
    json.dump({"model": "(i) データ損失だけの NN（T67 の設定、train_t79.py、新しい範囲 t78 の学習 240 本、seed 0〜4）",
               "range": {"c_Pa": [0, cs], "phi_deg": [p0, p0 + ps]},
               "net": f"63 → 64 → 64（tanh）→ 2、sigmoid で c = s0·{cs:g} Pa、φ = {p0:g} + s1·{ps:g} deg。y = x W^T + b",
               "input": "z = (x − mu) / sd（mu・sd は t78 の学習 240 本）。x の並びは input_names（区切り 1〜12 × lift・tilt・drive・depth・speed、地形3成分）",
               "features": "bull_ope.estimation.features（T76 版、build_dataset.py の T66 と同じ定義。区切り 0.625 m・行の選び方・地形は最後の区切りの平均）",
               "units": {"lift": "kN", "tilt": "kN", "drive": "kN", "depth": "m", "speed": "m/s", "terr": "m³"},
               "estimate": "seed 0〜4 の (c, φ) の平均。雑音は足さない",
               "source": "analysis/pinn/train_t79.py export", "dataset": "data/pinn/t78/dataset.npz",
               "input_names": list(INPUT_NAMES)},
              open(os.path.join(d, "model_i.json"), "w"), ensure_ascii=False, indent=1)
    # torch との差（テスト）と、1 本の推論の時間
    est = Estimator(os.path.join(d, "model_i.npz"))
    D = load("t78")
    te = np.where(D["split"] == "test")[0]
    ps_np = est.predict_seeds(D["X"][te])
    tp = np.array([r["result"]["test"]["pred"] for r in runs])
    assert all(r["result"]["test"]["names"] == list(D["names"][te]) for r in runs)
    x1 = D["X"][te[:1]]
    est.predict(x1)
    n = 2000
    t0 = time.perf_counter()
    for _ in range(n):
        est.predict(x1)
    dt = (time.perf_counter() - t0) / n
    t0 = time.perf_counter()
    Estimator(os.path.join(d, "model_i.npz"))
    t_load = time.perf_counter() - t0
    rep = dict(max_diff_c_Pa=float(np.abs(ps_np - tp)[:, :, 0].max()), max_diff_phi_deg=float(np.abs(ps_np - tp)[:, :, 1].max()),
               predict_one_ms=dt * 1e3, load_ms=t_load * 1e3)
    print(rep)
    json.dump(rep, open(os.path.join(d, "export_check.json"), "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["repro", "main", "export"])
    a = ap.parse_args()
    {"repro": repro, "main": main_runs, "export": export}[a.mode]()
