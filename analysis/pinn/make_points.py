"""
T66：PINN の学習データの点の一覧を data/pinn/t66/points.csv に書く。

置き場所: analysis/pinn/make_points.py
使い方（コンテナ内、install/setup.bash を source して）:
  python3 analysis/pinn/make_points.py [--out data/pinn/t66/points.csv]

点と分け方はエピソードの定義（bull_ope.episodes.sandbox.ex_pinn の t66_points・split_t66）から作る。
列：episode_name・point・index・c_Pa・phi_deg・split・sobol_seed・split_seed。
  シミュレーションの乱数（エピソードの seed）は土質・操作に使わない（すべて固定）ので、点の再現には
  sobol_seed・split_seed で足りる。実際に回したエピソードの seed は episodes.jsonl にあり、build_dataset.py が付ける。
"""
import argparse
import csv
import os

from bull_ope.episodes.sandbox import ex_pinn as P

WS = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="t66", choices=list(P.SETS), help="点の組（T78 は t78）")
    ap.add_argument("--out", default=None, help="既定：data/pinn/<set>/points.csv")
    a = ap.parse_args()
    a.out = a.out or os.path.join(WS, f"data/pinn/{a.set}/points.csv")
    S = P.SETS[a.set]
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    split = P.split(a.set)
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["episode_name", "point", "index", "c_Pa", "phi_deg", "split", "sobol_seed", "split_seed"])
        for i, (key, c, phi) in enumerate(P.points(a.set)):
            w.writerow([f"ex_pinn_{a.set}_{key}", key, i, c, phi, split[i], S["sobol_seed"], S["split_seed"]])
    n = {s: sum(v == s for v in split.values()) for s in P.SPLIT_SIZES}
    print(f"{a.out}：{len(split)} 点 {n}")


if __name__ == "__main__":
    main()
