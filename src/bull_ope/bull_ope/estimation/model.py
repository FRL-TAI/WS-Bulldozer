"""
推定器 (i)（データ損失だけの NN、T67 の設定）の numpy の順伝播（T76）。

モデルの npz（analysis/pinn/export_t76.py が書く）：
  mu, sd            (63,)   入力の z 値の統計（学習 240 本）
  W1_s, b1_s, W2_s, b2_s, W3_s, b3_s   seed s のネット 63 → 64 → 64（tanh）→ 2（PyTorch の Linear と同じく y = x W^T + b）
  seeds             使った seed
  input_names       入力の並び（features.INPUT_NAMES と同じ）
  c_scale, phi0, phi_scale   出力の写し方：c = sigmoid(o0)·c_scale [Pa]、φ = phi0 + sigmoid(o1)·phi_scale [deg]
推定値は seed ごとの (c, φ) の平均（雑音は足さない）。
"""
import numpy as np

from .features import INPUT_NAMES


class Estimator:
    def __init__(self, path):
        d = np.load(path)
        self.mu, self.sd = d["mu"], d["sd"]
        self.seeds = [int(s) for s in d["seeds"]]
        self.nets = [tuple(d[f"{k}_{s}"] for k in ("W1", "b1", "W2", "b2", "W3", "b3")) for s in self.seeds]
        self.c_scale, self.phi0, self.phi_scale = float(d["c_scale"]), float(d["phi0"]), float(d["phi_scale"])
        names = tuple(str(x) for x in d["input_names"])
        if names != INPUT_NAMES:
            raise ValueError("モデルの入力の並びが features.INPUT_NAMES と違います")

    def predict_seeds(self, X):
        """X：(B, 63) の生の入力。返り値 (S, B, 2) の [c (Pa), φ (deg)]"""
        z = (np.atleast_2d(X) - self.mu) / self.sd
        out = []
        for W1, b1, W2, b2, W3, b3 in self.nets:
            h = np.tanh(z @ W1.T + b1)
            h = np.tanh(h @ W2.T + b2)
            s = 1.0 / (1.0 + np.exp(-(h @ W3.T + b3)[:, :2]))
            out.append(np.c_[s[:, 0] * self.c_scale, self.phi0 + s[:, 1] * self.phi_scale])
        return np.array(out)

    def predict(self, X):
        """(B, 2) の 5 seed の平均 [c (Pa), φ (deg)]"""
        return self.predict_seeds(X).mean(0)
