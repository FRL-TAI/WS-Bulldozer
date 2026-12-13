"""
T66：PINN の学習データの記録を点検する（check_recording を 1 本ずつ、その点の土質で回す ＋ 失速・深さのずれ）。

置き場所: analysis/pinn/check_t66.py
使い方（コンテナ内、ワークスペース直下）:
  python3 analysis/pinn/check_t66.py data/pinn/t66/check [--report data/pinn/t66/check/check_t66.md]
  python3 analysis/pinn/check_t66.py data/pinn/t66/prod  [--report data/pinn/t66/prod/check_t66.md]

<dir>/run_*/episodes.jsonl のすべての行について：
  - check_recording（analysis/validation/check_recording.py の check_file）を、ラベルの確認をその行の土質（c・φ・ρ）にして回す。
    記録ごとの判定は、項目の中でいちばん悪いもの（NG > WARN > OK）。
  - 失速の行の割合（running で前進の指令がある行のうち、v_forward < 0.2 × 指令の行。check_t60 と同じ）。
  - 深さのずれの 95% 点（check_t60 の select_rows で選んだ行のうち distance ≤ 8.125 m）。
  - lowering の行数、走行距離。
<dir>/check_t66.json に記録ごとの結果を書く（build_dataset.py が使う）。
"""
import argparse
import glob
import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(WS, "analysis", "validation"))
sys.path.insert(0, os.path.join(WS, "analysis", "design"))
import check_recording as cr                 # noqa: E402
import check_t60 as t60                      # noqa: E402

L_TASK = 8.125
DEV_LIMIT = 0.04
RANK = {"OK": 0, "WARN": 1, "NG": 2}


def rows_of(d):
    out = []
    for j in sorted(glob.glob(os.path.join(d, "run_*", "episodes.jsonl"))):
        for line in open(j, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                r["_dir"] = os.path.dirname(j)
                out.append(r)
    return out


def inspect(r):
    path = os.path.join(r["_dir"], r["file"]) if r.get("file") else None
    res = dict(episode_name=r["episode_name"], run=os.path.basename(r["_dir"]), file=r.get("file"),
               status=r.get("status"), seed=r.get("seed"), c=r.get("soil_cohesion"), phi=r.get("soil_friction_angle_deg"),
               heightgrid_rows=r.get("heightgrid_rows"), run_distance=r.get("run_distance"), run_time=r.get("run_time"))
    if path is None or not os.path.exists(path):
        res.update(verdict="NG", items=[["CSV", "NG", "CSV がない"]])
        return res
    soil = {"c": r["soil_cohesion"], "phi": r["soil_friction_angle_deg"], "rho": r["soil_density"]}
    _, df, items = cr.check_file(path, soil)
    res["items"] = [list(x) for x in items]
    res["verdict"] = max((x[1] for x in items), key=lambda v: RANK[v]) if items else "NG"
    if str(r.get("status")) != "ok":
        res["verdict"] = "NG"
    res["lowering_rows"] = int((df["phase"] == "lowering").sum()) if "phase" in df else 0
    rows, ndrop, t_in = t60.select_rows(df, 0.12)
    st = t60.episode_stats(df, rows)
    res["stall"] = st["stall"]
    res["fx_max_kN"] = st["fx_max"]
    res["depth_max"] = st["depth_max"]
    res["t_in"] = t_in
    if rows is not None and len(rows):
        rr = rows[rows["distance"] <= L_TASK + 1e-9]
        res["dev95"] = float(np.percentile(np.abs(rr["depth"] - rr["target_depth"]), 95)) if len(rr) else math.nan
        res["dist_max"] = float(rows["distance"].max())
    else:
        res["dev95"] = math.nan
        res["dist_max"] = math.nan
    return res


def fmt(v, f="{:.3f}"):
    return "—" if v is None or (isinstance(v, float) and not math.isfinite(v)) else f.format(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--report", default=None)
    a = ap.parse_args()
    d = os.path.join(WS, a.dir) if not os.path.isabs(a.dir) else a.dir
    res = [inspect(r) for r in rows_of(d)]
    with open(os.path.join(d, "check_t66.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=float)

    n = {k: sum(x["verdict"] == k for x in res) for k in RANK}
    L = [f"# T66 の記録の点検（{a.dir}）", "",
         f"- 記録 {len(res)} 本：OK {n['OK']}・WARN {n['WARN']}・NG {n['NG']}",
         f"- 深さのずれの 95% 点（8.125 m まで）が {DEV_LIMIT * 100:g} cm を超えた記録："
         f"{sum((x.get('dev95') or 0) > DEV_LIMIT for x in res)} 本",
         f"- 失速の行がある記録：{sum((x.get('stall') or 0) > 0 for x in res)} 本",
         f"- lowering 0 行の記録：{sum(x.get('lowering_rows', 0) == 0 for x in res)} 本", "",
         "| エピソード | c [kPa] | φ [°] | status | 判定 | WARN・NG の項目 | lowering 行 | 失速の割合 | 深さのずれ 95% [cm] | 最大の深さ [cm] | 最大 −F_x [kN] | 走行距離 [m] | グリッド行 |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in sorted(res, key=lambda x: x["episode_name"]):
        bad = "；".join(f"{i[0]}：{i[2]}" for i in x.get("items", []) if i[1] != "OK") or "—"
        L.append(f"| {x['episode_name']} | {fmt((x['c'] or 0) / 1e3, '{:.2f}')} | {fmt(x['phi'], '{:.2f}')} | {x['status']} | {x['verdict']} | {bad} | "
                 f"{x.get('lowering_rows', '—')} | {fmt(x.get('stall'))} | {fmt((x.get('dev95') or math.nan) * 100, '{:.2f}')} | "
                 f"{fmt((x.get('depth_max') or math.nan) * 100, '{:.1f}')} | {fmt(x.get('fx_max_kN'), '{:.1f}')} | "
                 f"{fmt(x.get('run_distance'), '{:.2f}')} | {x.get('heightgrid_rows')} |")
    txt = "\n".join(L) + "\n"
    print(txt)
    if a.report:
        with open(os.path.join(WS, a.report) if not os.path.isabs(a.report) else a.report, "w") as f:
            f.write(txt)


if __name__ == "__main__":
    main()
