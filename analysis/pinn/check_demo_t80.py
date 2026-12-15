"""
T80 手順2・3：estimate_demo の回（demo.jsonl）を確かめる（check_demo_t76.py をモデルを選べる形にしたもの）。
  - 推論を出した時刻 < 開始位置に着いた時刻
  - 実行中に作った入力（x_live）と、その回の記録の CSV からオフラインで作り直した入力の差（基準 1e-6）、推定値の差（1e-3）
  - 真値・推定値・誤差の表（T79 のテストの RMSE〔c 0.59 kPa・φ 3.00°〕の 3 倍を超える本に印）
  - T77 の基準点（c2f30 など）なら、T79 で同じ土の基準の記録 15 本に通した推定値の平均・標準偏差と並べる

置き場所: analysis/pinn/check_demo_t80.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/check_demo_t80.py data/pinn/t80/demo/<実行名> [--model data/pinn/t79/model_i/model_i.npz]
出力：<実行名>/check_demo_t80.md・.json
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(WS, "src", "bull_ope"))
from bull_ope.estimation.features import features_from_csv   # noqa: E402
from bull_ope.estimation.model import Estimator   # noqa: E402

MODEL = "data/pinn/t79/model_i/model_i.npz"
SUMMARY_T79 = "data/pinn/t79/summary_t79.json"
TOL_X, TOL_Y = 1e-6, 1e-3
RMSE_C_KPA, RMSE_PHI = 0.59, 3.00   # T79 のテスト 30 本（5 seed の平均）


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--model", default=MODEL)
    a = ap.parse_args()
    run = a.run if os.path.isabs(a.run) else os.path.join(WS, a.run)
    est = Estimator(os.path.join(WS, a.model))
    refs = json.load(open(os.path.join(WS, SUMMARY_T79)))["refs"]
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
        # jsonl の推定値と、この --model でもう一度推論した値の差（モデルの取り違えの確認）
        dy_rec = np.abs(y_live[0] - [r["c_hat_Pa"], r["phi_hat_deg"]])
        ec, ep = (r["c_hat_Pa"] - r["c_true_Pa"]) / 1e3, r["phi_hat_deg"] - r["phi_true_deg"]
        before = r["t_inference"] < r["t_arrive"]
        match = bool(nan_mis == 0 and dx <= TOL_X and dy[0] <= TOL_Y and dy[1] <= TOL_Y and dy_rec[0] <= TOL_Y and dy_rec[1] <= TOL_Y)
        all_ok &= before and match and bool(r.get("inference_ok"))
        ref = refs.get(r["point"])
        rows.append(dict(point=r["point"], status="ok", c_true_kPa=r["c_true_Pa"] / 1e3, c_hat_kPa=r["c_hat_Pa"] / 1e3, err_c_kPa=ec,
                         phi_true=r["phi_true_deg"], phi_hat=r["phi_hat_deg"], err_phi=ep,
                         over3x=bool(abs(ec) > 3 * RMSE_C_KPA or abs(ep) > 3 * RMSE_PHI),
                         ref_mean=None if ref is None else [ref["y"][0] + ref["bias"][0], ref["y"][1] + ref["bias"][1]],
                         ref_sd=None if ref is None else ref["sd"],
                         z_vs_ref=None if ref is None else [(r["c_hat_Pa"] / 1e3 - ref["y"][0] - ref["bias"][0]) / ref["sd"][0],
                                                            (r["phi_hat_deg"] - ref["y"][1] - ref["bias"][1]) / ref["sd"][1]],
                         t_raise=r.get("t_raise"), t_return_start=r["t_return_start"], t_inference=r["t_inference"],
                         t_arrive=r["t_arrive"], inference_before_arrive=bool(before), arrive_distance=r["arrive_distance"],
                         arrive_lateral=r.get("arrive_lateral"), return_start_distance=r["return_start_distance"],
                         inference_wall_ms=r["inference_wall_ms"], max_abs_diff_input=dx, nan_mismatch=nan_mis,
                         diff_c_Pa=float(dy[0]), diff_phi_deg=float(dy[1]),
                         diff_rec_c_Pa=float(dy_rec[0]), diff_rec_phi_deg=float(dy_rec[1]),
                         live_matches_offline=bool(match), rows=r.get("rows")))
    ok = [x for x in rows if x.get("status") == "ok"]
    md = [f"モデル：{a.model}", "",
          "| 土 | c 真値 [kPa] | ĉ [kPa] | 誤差 [kPa] | φ 真値 [°] | φ̂ [°] | 誤差 [°] | 3 倍超え | T79 の基準の記録 ĉ・φ̂（平均 ± 標準偏差） |",
          "|---|---|---|---|---|---|---|---|---|"]
    for x in ok:
        refc = "—" if x["ref_mean"] is None else (f"{x['ref_mean'][0]:.2f} ± {x['ref_sd'][0]:.2f}・"
                                                  f"{x['ref_mean'][1]:.2f} ± {x['ref_sd'][1]:.2f}")
        md.append(f"| {x['point']} | {x['c_true_kPa']:.2f} | {x['c_hat_kPa']:.2f} | {x['err_c_kPa']:+.2f} | {x['phi_true']:.2f} | "
                  f"{x['phi_hat']:.2f} | {x['err_phi']:+.2f} | {'○' if x['over3x'] else ''} | {refc} |")
    md += ["", "| 土 | 刃を上げた | 戻り始め | 推論を出した | 着いた | 推論 < 着いた | 着いた距離 [m] | 推論 [ms] | 入力の差の最大 | 推定値の差 c [Pa]・φ [°] |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    md += [f"| {x['point']} | {x['t_raise']:.2f} | {x['t_return_start']:.2f} | {x['t_inference']:.2f} | {x['t_arrive']:.2f} | "
           f"{'○' if x['inference_before_arrive'] else '×'} | {x['arrive_distance']:.3f} | {x['inference_wall_ms']:.2f} | "
           f"{x['max_abs_diff_input']:.1e} | {x['diff_c_Pa']:.1e}・{x['diff_phi_deg']:.1e} |" for x in ok]
    for x in rows:
        if x.get("status") != "ok":
            md.append(f"\n{x['point']}：{x['status']}")
    if ok:
        md += ["", f"RMSE（{len(ok)} 本）：c {np.sqrt(np.mean([x['err_c_kPa'] ** 2 for x in ok])):.2f} kPa、"
                   f"φ {np.sqrt(np.mean([x['err_phi'] ** 2 for x in ok])):.2f}°。時刻はシミュレーション時刻 [s]。推論はノードでの壁時計の時間"
                   "（入力を作る時間を含む）。"]
    md += ["", f"判定：{'すべて満たす' if all_ok else '満たさないものがある'}"]
    text = "\n".join(md)
    print(text)
    open(os.path.join(run, "check_demo_t80.md"), "w").write(text + "\n")
    json.dump(dict(model=a.model, rows=rows, ok=all_ok), open(os.path.join(run, "check_demo_t80.json"), "w"),
              ensure_ascii=False, indent=1)
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
