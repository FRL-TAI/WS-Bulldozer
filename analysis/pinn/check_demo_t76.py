"""
T76 手順6：estimate_demo の回（demo.jsonl）を確かめる。
  - 推論を出した時刻 < 開始位置に着いた時刻
  - 実行中に作った入力（x_live）と、その回の記録の CSV からオフラインで作り直した入力の差（基準 1e-6）、推定値の差（1e-3）
  - 真値・推定値・誤差の表（テストの RMSE〔c 1.78 kPa・φ 3.26°〕の 3 倍を超える本に印）

置き場所: analysis/pinn/check_demo_t76.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/check_demo_t76.py data/pinn/t76/demo/<実行名>
出力：<実行名>/check_demo_t76.md・.json
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(WS, "src", "bull_ope"))
from bull_ope.estimation.features import features_from_csv   # noqa: E402
from bull_ope.estimation.model import Estimator   # noqa: E402

MODEL = "data/pinn/t76/model_i.npz"
TOL_X, TOL_Y = 1e-6, 1e-3
RMSE_C_KPA, RMSE_PHI = 1.78, 3.26


def main():
    run = sys.argv[1]
    run = run if os.path.isabs(run) else os.path.join(WS, run)
    est = Estimator(os.path.join(WS, MODEL))
    recs = [json.loads(l) for l in open(os.path.join(run, "demo.jsonl"), encoding="utf-8")]
    rows, all_ok = [], True
    for r in recs:
        if r.get("status") != "ok":
            rows.append(dict(point=r["point"], status=r.get("status")))
            all_ok = False
            continue
        x_live = np.array(r["x_live"], float)
        x_off, _ = features_from_csv(os.path.join(run, r["file"]))
        dx = float(np.nanmax(np.abs(x_live - x_off)))
        nan_mis = int((np.isnan(x_live) != np.isnan(x_off)).sum())
        y_live, y_off = est.predict(x_live[None]), est.predict(x_off[None])
        dy = np.abs(y_live - y_off)[0]
        ec, ep = (r["c_hat_Pa"] - r["c_true_Pa"]) / 1e3, r["phi_hat_deg"] - r["phi_true_deg"]
        before = r["t_inference"] < r["t_arrive"]
        match = nan_mis == 0 and dx <= TOL_X and dy[0] <= TOL_Y and dy[1] <= TOL_Y
        all_ok &= before and match and bool(r.get("inference_ok"))
        rows.append(dict(point=r["point"], status="ok", c_true_kPa=r["c_true_Pa"] / 1e3, c_hat_kPa=r["c_hat_Pa"] / 1e3, err_c_kPa=ec,
                         phi_true=r["phi_true_deg"], phi_hat=r["phi_hat_deg"], err_phi=ep,
                         over3x=bool(abs(ec) > 3 * RMSE_C_KPA or abs(ep) > 3 * RMSE_PHI),
                         t_raise=r.get("t_raise"), t_return_start=r["t_return_start"], t_inference=r["t_inference"],
                         t_arrive=r["t_arrive"], inference_before_arrive=bool(before), arrive_distance=r["arrive_distance"],
                         return_start_distance=r["return_start_distance"], inference_wall_ms=r["inference_wall_ms"],
                         max_abs_diff_input=dx, nan_mismatch=nan_mis, diff_c_Pa=float(dy[0]), diff_phi_deg=float(dy[1]),
                         live_matches_offline=bool(match), rows=r.get("rows")))
    ok = [x for x in rows if x.get("status") == "ok"]
    md = ["| 土 | c 真値 [kPa] | ĉ [kPa] | 誤差 [kPa] | φ 真値 [°] | φ̂ [°] | 誤差 [°] | 3 倍超え |",
          "|---|---|---|---|---|---|---|---|"]
    md += [f"| {x['point']} | {x['c_true_kPa']:.2f} | {x['c_hat_kPa']:.2f} | {x['err_c_kPa']:+.2f} | {x['phi_true']:.2f} | "
           f"{x['phi_hat']:.2f} | {x['err_phi']:+.2f} | {'○' if x['over3x'] else ''} |" for x in ok]
    md += ["", "| 土 | 刃を上げた | 戻り始め | 推論を出した | 着いた | 推論 < 着いた | 着いた距離 [m] | 入力の差の最大 | 推定値の差 c [Pa]・φ [°] |",
           "|---|---|---|---|---|---|---|---|---|"]
    md += [f"| {x['point']} | {x['t_raise']:.2f} | {x['t_return_start']:.2f} | {x['t_inference']:.2f} | {x['t_arrive']:.2f} | "
           f"{'○' if x['inference_before_arrive'] else '×'} | {x['arrive_distance']:.3f} | {x['max_abs_diff_input']:.1e} | "
           f"{x['diff_c_Pa']:.1e}・{x['diff_phi_deg']:.1e} |" for x in ok]
    if ok:
        md += ["", f"RMSE（{len(ok)} 本）：c {np.sqrt(np.mean([x['err_c_kPa'] ** 2 for x in ok])):.2f} kPa、"
                   f"φ {np.sqrt(np.mean([x['err_phi'] ** 2 for x in ok])):.2f}°。時刻はシミュレーション時刻 [s]。"]
    md += ["", f"判定：{'すべて満たす' if all_ok else '満たさないものがある'}"]
    text = "\n".join(md)
    print(text)
    open(os.path.join(run, "check_demo_t76.md"), "w").write(text + "\n")
    json.dump(dict(rows=rows, ok=all_ok), open(os.path.join(run, "check_demo_t76.json"), "w"), ensure_ascii=False, indent=1)
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
