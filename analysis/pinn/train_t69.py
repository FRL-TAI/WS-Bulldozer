"""
T69 手順3：FEE の Q をくさびの上面の荷重 Q_w にして、(ii)・(iii) を T67 と同じ条件で学習し直す。ベースライン (iv) も Q_w で当てはめ直す（参考）。

置き場所: analysis/pinn/train_t69.py
使い方（WSL 側の仮想環境。ワークスペース直下で。先に build_qw_t69.py）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t69.py grid         # (ii)・(iii) の λ の格子 × 5 seed
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/train_t69.py baseline     # (iv) を Q_w で（検証・テスト）
決定：notes の decisions/2026-12-13_T68の未解決の扱いとQ_wでの学習のし直し.md（決定1）

train_t67.py をそのまま使い、次の2つだけを差し替える（train_t67.py のファイルと既存の動作は変えない）：
  - load：幾何の dict に Q_w（data/pinn/t69/dataset_qw.npz、区切り 1〜12）を足す。
  - fee_x：fee.py に Q=Q_w を渡す。
λ の格子・ネット・入力・雑音・分け方・早期終了・seed は T67 と同じ。(i) は学習し直さない（T67 の結果を使う）。
Q_w は FEE の項（学習の損失）にだけ使い、ネットの入力には入れない。
出力：data/pinn/t69/runs/*.json（形式は T67 と同じ）、baseline_<split>.npz。
"""
import argparse
import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import torch
from scipy.optimize import least_squares

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fee as F                                  # noqa: E402
import train_t67 as T                            # noqa: E402

WS = T.WS
QW = "data/pinn/t69/dataset_qw.npz"
T.OUT = "data/pinn/t69/runs"
_load67 = T.load


def load(exclude_dev=False):
    D = _load67(exclude_dev)
    z = np.load(os.path.join(WS, QW))
    assert (z["episode_name"].astype(str) == D["names"]).all()
    D["g"]["Q"] = z["Q_w"]
    return D


def fee_x(theta, g):
    c = theta[:, 0:1] * T.C_SCALE
    ph = theta[:, 1:2] * T.PHI_SCALE + T.PHI0
    hx, _ = F.fee(g["d"], g["alpha"], g["V"], c, ph, g["w"], Q=g["Q"])
    return hx


T.load = load
T.fee_x = fee_x


# ---------------------------------------------------------------- (iv) ベースライン（Q_w）
def fit_one(g, fx):
    """baseline_t67.fit_one と同じ手順（格子 → least_squares）で、FEE の Q を Q_w にしたもの"""
    lo, hi = np.array([0.0, 25.0]), np.array([30.0, 50.0])
    cg = torch.arange(0.0, 30e3 + 1, 500.0, dtype=torch.float64)
    pg = torch.arange(25.0, 50.0 + 1e-9, 0.5, dtype=torch.float64)
    C, P = torch.meshgrid(cg, pg, indexing="ij")
    with torch.no_grad():
        hx, _ = F.fee(g["d"][None, None, :], g["alpha"][None, None, :], g["V"][None, None, :], C[..., None], P[..., None],
                      g["w"][None, None, :], Q=g["Q"][None, None, :])
    sse = ((hx.numpy() - fx[None, None, :]) ** 2).sum(-1)
    i, j = np.unravel_index(np.nanargmin(sse), sse.shape)
    x0 = np.clip(np.array([float(cg[i]) / 1e3, float(pg[j])]), lo + 1e-6, hi - 1e-6)

    def res(x):
        with torch.no_grad():
            h, _ = F.fee(g["d"], g["alpha"], g["V"], x[0] * 1e3, x[1], g["w"], Q=g["Q"])
        return h.numpy() - fx

    r = least_squares(res, x0, bounds=(lo, hi), method="trf", diff_step=1e-4)
    x = r.x if (r.cost * 2 <= sse[i, j] + 1e-9) else np.array([float(cg[i]) / 1e3, float(pg[j])])
    at_b = bool(np.any(np.isclose(x, lo, atol=1e-3) | np.isclose(x, hi, atol=1e-3)))
    return np.array([x[0] * 1e3, x[1]]), float(np.sqrt(2 * r.cost / len(fx))), at_b


def baseline(split):
    ds = dict(np.load(os.path.join(WS, T.DS)))
    z = np.load(os.path.join(WS, QW))
    m = ds["split"] == split
    n = len(ds["split"])
    d = {k: (v[m] if isinstance(v, np.ndarray) and v.ndim and v.shape[0] == n else v) for k, v in ds.items()}
    g = F.geom_from_npz(d)
    g["Q"] = torch.as_tensor(z["Q_w"][m], dtype=torch.float64)
    fx = F.forces_from_npz(d)[0].numpy()
    preds, rms, atb = [], [], []
    for k in range(m.sum()):
        p, r, b = fit_one({kk: v[k] for kk, v in g.items()}, fx[k])
        preds.append(p), rms.append(r), atb.append(b)
    P, Y = np.array(preds), d["y"]
    err = P - Y
    rc, rp = np.sqrt((err[:, 0] ** 2).mean()) / 1e3, np.sqrt((err[:, 1] ** 2).mean())
    np.savez(os.path.join(WS, "data/pinn/t69", f"baseline_{split}.npz"), episode_name=d["episode_name"], y=Y, pred=P,
             fit_rms_kN=np.array(rms), at_bound=np.array(atb))
    print(f"ベースライン (iv) Q_w（{split} {m.sum()} 本、−F_x だけ）：RMSE c {rc:.3f} kPa、φ {rp:.3f}°；規格化した和 {rc / 30 + rp / 25:.4f}；"
          f"偏り c {err[:, 0].mean() / 1e3:+.3f} kPa、φ {err[:, 1].mean():+.3f}°；範囲の端 {sum(atb)}；残差 RMS の中央値 {np.median(rms):.3f} kN")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["grid", "baseline"])
    ap.add_argument("--procs", type=int, default=20)
    a = ap.parse_args()
    if a.mode == "baseline":
        for s in ("val", "test"):
            baseline(s)
        return
    cfgs = [c for c in T.grid_cfgs() if c["variant"] != "i"]
    t0 = time.time()
    with Pool(min(a.procs, len(cfgs))) as p:
        for tag, best, bep, rc, rp in p.imap_unordered(T.train_one, cfgs):
            print(f"{tag}: 検証 {best:.4f}（エポック {bep}）、テスト c {rc:.3f} kPa・φ {rp:.3f}°  [{time.time() - t0:.0f} s]", flush=True)


if __name__ == "__main__":
    main()
