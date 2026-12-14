"""
T76 手順2：(i)（T67 の設定）の 5 seed を回し直し、重み・z 値の統計を npz に書き出す。numpy の順伝播と torch の差を出す。

置き場所: analysis/pinn/export_t76.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/export_t76.py
出力（data/pinn/t76/）：
  model_i.npz・model_i.json   重み（seed 0〜4）・z 値の統計（学習 240 本）・入力の並び・出力の写し方
                              （src/bull_ope/bull_ope/estimation/model.py が読む）
  runs/i_lf0_lr0_s*.json      回し直した結果（train_t67.py と同じ形。data/pinn/t67/runs/ は変えない）
  export_t76.json             T67 の予測との差、numpy と torch の差
決定：notes の decisions/2026-12-15_推定の作業の後に戻りながら(i)で推論する.md

学習は train_t67.train_one をそのまま使う（出力先だけ data/pinn/t76/runs に替え、Net を作るたびにその物を控えて重みを取り出す）。
"""
import json
import os
import sys

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(WS, "src", "bull_ope"))
import train_t67 as T                            # noqa: E402
from bull_ope.estimation.features import INPUT_NAMES   # noqa: E402
from bull_ope.estimation.model import Estimator  # noqa: E402

OUT = "data/pinn/t76"
NETS = []


class KeepNet(T.Net):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        NETS.append(self)


def main():
    T.OUT = os.path.join(OUT, "runs")
    T.Net = KeepNet
    out = os.path.join(WS, OUT)
    os.makedirs(out, exist_ok=True)
    D = T.load()
    arrays = dict(mu=D["mu"], sd=D["sd"], seeds=np.array(T.SEEDS), input_names=np.array(INPUT_NAMES),
                  c_scale=T.C_SCALE, phi0=T.PHI0, phi_scale=T.PHI_SCALE)
    rep = {"seeds": {}}
    te = np.where(D["split"] == "test")[0]
    torch_pred = []
    for s in T.SEEDS:
        cfg = dict(variant="i", lfee=0, lr=0, seed=s)
        NETS.clear()
        tag, best, best_ep, rc, rp = T.train_one(cfg)
        net = NETS[-1]
        sd_ = {k: v.detach().numpy().copy() for k, v in net.state_dict().items()}
        arrays.update({f"W1_{s}": sd_["body.0.weight"], f"b1_{s}": sd_["body.0.bias"],
                       f"W2_{s}": sd_["body.2.weight"], f"b2_{s}": sd_["body.2.bias"],
                       f"W3_{s}": sd_["head.weight"], f"b3_{s}": sd_["head.bias"]})
        new = json.load(open(os.path.join(WS, T.OUT, tag + ".json")))
        old = json.load(open(os.path.join(WS, "data/pinn/t67/runs", tag + ".json")))
        pn, po = np.array(new["result"]["test"]["pred"]), np.array(old["result"]["test"]["pred"])
        same_names = new["result"]["test"]["names"] == old["result"]["test"]["names"]
        net.eval()
        with torch.no_grad():
            th, _ = net(torch.as_tensor((D["X"][te] - D["mu"]) / D["sd"]))
        th = th.numpy()
        torch_pred.append(np.c_[th[:, 0] * T.C_SCALE, th[:, 1] * T.PHI_SCALE + T.PHI0])
        rep["seeds"][s] = dict(best_epoch=best_ep, t67_best_epoch=old["best_epoch"], same_names=same_names,
                               max_abs_diff_vs_t67_c_Pa=float(np.abs(pn - po)[:, 0].max()),
                               max_abs_diff_vs_t67_phi_deg=float(np.abs(pn - po)[:, 1].max()),
                               rmse_c_kPa=rc, rmse_phi_deg=rp, t67_rmse_c_kPa=old["result"]["test"]["rmse_c_kPa"],
                               t67_rmse_phi_deg=old["result"]["test"]["rmse_phi_deg"])
        print(tag, rep["seeds"][s], flush=True)
    np.savez(os.path.join(out, "model_i.npz"), **arrays)
    json.dump({"model": "(i) データ損失だけの NN（T67 の設定、train_t67.py の variant i、seed 0〜4）",
               "net": "63 → 64 → 64（tanh）→ 2、sigmoid で c = s0·30000 Pa、φ = 25 + s1·25 deg。y = x W^T + b",
               "input": "z = (x − mu) / sd（mu・sd は学習 240 本）。x の並びは input_names（区切り 1〜12 × lift・tilt・drive・depth・speed、地形3成分）",
               "units": {"lift": "kN", "tilt": "kN", "drive": "kN", "depth": "m", "speed": "m/s", "terr": "m³"},
               "estimate": "seed 0〜4 の (c, φ) の平均。雑音は足さない",
               "source": "analysis/pinn/export_t76.py", "dataset": T.DS, "input_names": list(INPUT_NAMES)},
              open(os.path.join(out, "model_i.json"), "w"), ensure_ascii=False, indent=1)
    est = Estimator(os.path.join(out, "model_i.npz"))
    ps = est.predict_seeds(D["X"][te])
    tp = np.array(torch_pred)
    rep["numpy_vs_torch"] = dict(max_abs_diff_c_Pa_per_seed=float(np.abs(ps - tp)[:, :, 0].max()),
                                 max_abs_diff_phi_deg_per_seed=float(np.abs(ps - tp)[:, :, 1].max()),
                                 max_abs_diff_c_Pa_mean=float(np.abs(ps.mean(0) - tp.mean(0))[:, 0].max()),
                                 max_abs_diff_phi_deg_mean=float(np.abs(ps.mean(0) - tp.mean(0))[:, 1].max()))
    m = ps.mean(0)
    y = D["y"][te]
    rep["ensemble_test"] = dict(rmse_c_kPa=float(np.sqrt(((m[:, 0] - y[:, 0]) ** 2).mean()) / 1e3),
                                rmse_phi_deg=float(np.sqrt(((m[:, 1] - y[:, 1]) ** 2).mean())))
    print(json.dumps({k: rep[k] for k in ("numpy_vs_torch", "ensemble_test")}, ensure_ascii=False, indent=1))
    json.dump(rep, open(os.path.join(out, "export_t76.json"), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
