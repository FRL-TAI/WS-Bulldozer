"""
T76 手順3：記録の CSV から bull_ope.estimation.features で作った 63 入力が、T66 の dataset.npz の入力と一致するかを確かめる。
その入力での (i)（5 seed の平均）の推定値の差も出す。

置き場所: analysis/pinn/check_features_t76.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/check_features_t76.py [--all]
    既定はテスト 30 本（完了条件）。--all で 300 本すべて。
出力：data/pinn/t76/check_features_t76.json（--all のときは check_features_t76_all.json）
基準：入力の差の最大 ≤ 1e-6（z 値にする前）、推定値の差 ≤ 1e-3（c は Pa、φ は deg）。
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(WS, "src", "bull_ope"))
from bull_ope.estimation.features import INPUT_NAMES, SEQ_IN, features_from_csv   # noqa: E402
from bull_ope.estimation.model import Estimator   # noqa: E402

DS = "data/pinn/t66/dataset.npz"
SRC = "data/pinn/t66/prod"
MODEL = "data/pinn/t76/model_i.npz"
TOL_X, TOL_Y = 1e-6, 1e-3


def dataset_inputs(ds):
    cols = [str(x) for x in ds["seq_cols"]]
    inc = [cols.index(c) for c in SEQ_IN]
    seq = ds["seq"][:, 1:13, :][:, :, inc]
    return np.concatenate([seq.reshape(len(seq), -1), ds["terr"]], 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    ds = dict(np.load(os.path.join(WS, DS)))
    used = {u["episode_name"]: u["file"] for u in
            json.load(open(os.path.join(WS, "data/pinn/t66/dataset_sources.json"), encoding="utf-8"))["used"]}
    split = ds["split"].astype(str)
    ii = np.arange(len(split)) if a.all else np.where(split == "test")[0]
    Xd = dataset_inputs(ds)[ii]
    Xf, cnt_ok = [], []
    for i in ii:
        name = str(ds["episode_name"][i])
        x, info = features_from_csv(os.path.join(WS, SRC, used[name]))
        Xf.append(x)
        cnt_ok.append(bool(np.array_equal(info["seq_count"], ds["seq_count"][i])))
    Xf = np.array(Xf)
    dx = np.abs(Xf - Xd)
    nan_mis = int((np.isnan(Xf) != np.isnan(Xd)).sum())
    est = Estimator(os.path.join(WS, MODEL))
    pf, pd_ = est.predict(Xf), est.predict(Xd)
    dy = np.abs(pf - pd_)
    per_col = {INPUT_NAMES[j]: float(np.nanmax(dx[:, j])) for j in range(dx.shape[1])}
    worst = sorted(per_col.items(), key=lambda kv: -kv[1])[:5]
    rep = dict(n=len(ii), which="all" if a.all else "test", nan_mismatch=nan_mis, seq_count_equal=int(sum(cnt_ok)),
               max_abs_diff_input=float(np.nanmax(dx)), worst_inputs=worst,
               max_abs_diff_c_Pa=float(dy[:, 0].max()), max_abs_diff_phi_deg=float(dy[:, 1].max()),
               ok=bool(nan_mis == 0 and np.nanmax(dx) <= TOL_X and dy.max() <= TOL_Y))
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    fn = "check_features_t76_all.json" if a.all else "check_features_t76.json"
    json.dump(rep, open(os.path.join(WS, "data/pinn/t76", fn), "w"), ensure_ascii=False, indent=1)
    sys.exit(0 if rep["ok"] else 1)


if __name__ == "__main__":
    main()
