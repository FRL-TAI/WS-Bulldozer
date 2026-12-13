"""
T67 手順3：ベースライン (iv)。テスト 30 本で、1 本ごとに区切り 1〜12 の −F_x へ FEE を最小二乗で当てはめ、(c, φ) を求める。

置き場所: analysis/pinn/baseline_t67.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/baseline_t67.py [--split test]

決定：notes の decisions/2026-12-13_FEEの向きの扱いとT67の再開.md（−F_x だけに当てはめる、A の幾何、δ = 22.62°）
  - 範囲の制約：c 0〜30 kPa、φ 25〜50°。
  - 解き方：格子（c 0.5 kPa・φ 0.5° おき）で残差の二乗和が最小の点を探し、そこから scipy の least_squares（範囲つき、trf）で詰める。
  - 推論にも −F_x（実機では測れない）を使う点が PINN と違う。
出力：data/pinn/t67/baseline_<split>.npz（episode_name・y・pred・at_bound）と、標準出力の RMSE。
"""
import argparse
import os
import sys

import numpy as np
import torch
from scipy.optimize import least_squares

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fee as F                                  # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
C_RANGE = (0.0, 30e3)
PHI_RANGE = (25.0, 50.0)


def fit_one(g, fx):
    """g：1 本の幾何（各 (12,) のテンソル）、fx：記録の −F_x (12,) [kN]"""
    cg = torch.arange(C_RANGE[0], C_RANGE[1] + 1, 500.0, dtype=torch.float64)
    pg = torch.arange(PHI_RANGE[0], PHI_RANGE[1] + 1e-9, 0.5, dtype=torch.float64)
    C, P = torch.meshgrid(cg, pg, indexing="ij")
    with torch.no_grad():
        hx, _ = F.fee(g["d"][None, None, :], g["alpha"][None, None, :], g["V"][None, None, :],
                      C[..., None], P[..., None], g["w"][None, None, :])
    sse = ((hx.numpy() - fx[None, None, :]) ** 2).sum(-1)
    i, j = np.unravel_index(np.nanargmin(sse), sse.shape)
    x0 = np.array([float(cg[i]) / 1e3, float(pg[j])])

    def res(x):
        with torch.no_grad():
            h, _ = F.fee(g["d"], g["alpha"], g["V"], x[0] * 1e3, x[1], g["w"])
        return h.numpy() - fx

    lo = np.array([C_RANGE[0] / 1e3, PHI_RANGE[0]])
    hi = np.array([C_RANGE[1] / 1e3, PHI_RANGE[1]])
    x0 = np.clip(x0, lo + 1e-6, hi - 1e-6)
    r = least_squares(res, x0, bounds=(lo, hi), method="trf", diff_step=1e-4, x_scale=np.array([1.0, 1.0]))
    x = r.x if (r.cost * 2 <= sse[i, j] + 1e-9) else np.array([float(cg[i]) / 1e3, float(pg[j])])
    at_b = bool(np.isclose(x[0], lo[0], atol=1e-3) or np.isclose(x[0], hi[0], atol=1e-3)
                or np.isclose(x[1], lo[1], atol=1e-3) or np.isclose(x[1], hi[1], atol=1e-3))
    return np.array([x[0] * 1e3, x[1]]), float(np.sqrt(2 * r.cost / len(fx))), at_b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ds", default="data/pinn/t67/dataset_fee.npz")
    ap.add_argument("--split", default="test")
    ap.add_argument("--out", default="data/pinn/t67")
    a = ap.parse_args()
    ds = dict(np.load(os.path.join(WS, a.ds)))
    m = ds["split"] == a.split
    n = len(ds["split"])
    d = {k: (v[m] if isinstance(v, np.ndarray) and v.ndim and v.shape[0] == n else v) for k, v in ds.items()}
    g = F.geom_from_npz(d)
    fx = F.forces_from_npz(d)[0].numpy()
    preds, rms, atb = [], [], []
    for k in range(m.sum()):
        p, r, b = fit_one({kk: v[k] for kk, v in g.items()}, fx[k])
        preds.append(p), rms.append(r), atb.append(b)
    P, Y = np.array(preds), d["y"]
    err = P - Y
    rmse_c, rmse_p = np.sqrt((err[:, 0] ** 2).mean()) / 1e3, np.sqrt((err[:, 1] ** 2).mean())
    np.savez(os.path.join(WS, a.out, f"baseline_{a.split}.npz"), episode_name=d["episode_name"], y=Y, pred=P,
             fit_rms_kN=np.array(rms), at_bound=np.array(atb))
    print(f"ベースライン (iv)（{a.split} {m.sum()} 本、−F_x だけ）：RMSE c {rmse_c:.3f} kPa、φ {rmse_p:.3f}°；"
          f"規格化した和 {rmse_c / 30 + rmse_p / 25:.4f}；偏り c {err[:, 0].mean() / 1e3:+.3f} kPa、φ {err[:, 1].mean():+.3f}°；"
          f"範囲の端に張り付いた本数 {sum(atb)}；当てはめの残差 RMS の中央値 {np.median(rms):.3f} kN")


if __name__ == "__main__":
    main()
