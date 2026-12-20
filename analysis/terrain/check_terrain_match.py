#!/usr/bin/env python3
"""
地形の高さの格子（<名前>_terrain.npz、/d37pxi_24/soil_state、T83b6）が、今までの値と合うかを確かめる。

  1. ground_vis_025cm〜_200cm（soil_truth）：同じ sim_time の格子を、刃先の中点 ＋ d·前方（水平、yaw の向き）で双一次補間して比べる。
  2. pile_volume_vis（soil_truth）：同じ sim_time の格子で、PileVolume.VisVol と同じ範囲
     （刃先の中点を原点、前方 −pile_back_offset〜2.0 m・横 ±1.48 m に中心が入るマス）の Σ max(elevation − elevation_initial, 0)·A を求めて比べる。
     h0 は elevation_initial で代える（地形の加工のないエピソードでは、シーンを読み込んだ直後の高さと同じ）。
  3. /sim/height_grid の h_vis（_heightgrid.csv、エピソード座標系）：同じ sim_time の格子を、その点で双一次補間して比べる。
     HeightGridProbe の sim_time は AGX の時計なので、刃先の進んだ距離が合うように時計の差を 0.02 s 刻みで求めて合わせる。
     同じ sim_time の格子がないので、いちばん近い格子（|Δt| ≤ 0.07 s）と、刃先から 1.5 m 以上後ろか 4 m より前の点（山が動く所を除く）だけで比べる。
     エピソード座標系 → world は、格子の記録の最初の刃先（ep*.csv の edge_x・edge_y と heightgrid の edge_x・edge_y の対応）と開始時の yaw から求める。
  4. 時間の変化：走り始め・途中・終わりの、機体の通り道（y = 開始の y ± 1.2 m）の中央の断面の、elevation − elevation_initial。

使い方：python3 analysis/terrain/check_terrain_match.py <run のフォルダ> [--out <結果を書くフォルダ>]
"""
import argparse
import glob
import json
import os

import numpy as np
import pandas as pd
from scipy.interpolate import RegularGridInterpolator

D = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0]


def interp(z, k):
    # 行は x が減る、列は y が減る → 増える向きに並べ替える
    x, y = z["x"][::-1], z["y"][::-1]
    return RegularGridInterpolator((x, y), z["elevation"][k][::-1, ::-1], bounds_error=False, fill_value=np.nan)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--out")
    a = ap.parse_args()
    out = a.out or a.run
    os.makedirs(out, exist_ok=True)
    res = {}
    for npz in sorted(glob.glob(os.path.join(a.run, "*_terrain.npz"))):
        base = npz[:-len("_terrain.npz")]
        z = np.load(npz)
        df = pd.read_csv(base + ".csv")
        tg = z["sim_time"]
        st = df["sim_time"].to_numpy()
        # 同じ sim_time の行（Unity は同じ物理のステップの Time.fixedTimeAsDouble を入れる）
        i1 = np.clip(np.searchsorted(st, tg), 0, len(st) - 1)
        i0 = np.clip(i1 - 1, 0, len(st) - 1)
        idx = np.where(np.abs(st[i0] - tg) < np.abs(st[i1] - tg), i0, i1)
        same = np.abs(st[idx] - tg) < 1e-4
        r = {"frames": int(len(tg)), "frames_with_same_sim_time": int(same.sum())}
        res_cell = float(z["resolution"])
        X, Y = np.meshgrid(z["x"], z["y"], indexing="ij")

        # 1. ground_vis_*
        d1, d2 = [], []
        for k in np.nonzero(same)[0]:
            row = df.iloc[idx[k]]
            if row["phase"] not in ("lowering", "running", "raising"):
                continue
            f = interp(z, k)
            ex, ey, yaw = row["edge_x"], row["edge_y"], row["yaw"]
            pts = np.array([[ex + d * np.cos(yaw), ey + d * np.sin(yaw)] for d in D])
            g = f(pts)
            ref = np.array([row[f"ground_vis_{int(round(d * 100)):03d}cm"] for d in D])
            d1.append(g - ref)
            # 2. pile_volume_vis
            lx = (X - ex) * np.cos(yaw) + (Y - ey) * np.sin(yaw)
            ly = -(X - ex) * np.sin(yaw) + (Y - ey) * np.cos(yaw)
            inr = (lx >= -row["pile_back_offset"]) & (lx <= 2.0) & (np.abs(ly) <= 1.48)
            v = float(np.sum(np.maximum(z["elevation"][k] - z["elevation_initial"], 0)[inr]) * res_cell ** 2)
            d2.append((row["sim_time"], v, row["pile_volume_vis"]))
        d1 = np.abs(np.concatenate(d1))
        r["ground_vis"] = {"n": int(d1.size), "median_abs_mm": float(np.median(d1) * 1e3),
                           "p95_abs_mm": float(np.percentile(d1, 95) * 1e3), "max_abs_mm": float(d1.max() * 1e3)}
        d2 = np.array(d2)
        big = d2[:, 2] > 0.2   # 山がある時刻（0.2 m3 超）で比を見る
        rel = (d2[big, 1] - d2[big, 2]) / d2[big, 2]
        r["pile_volume_vis"] = {"n": int(len(d2)), "n_over_0.2m3": int(big.sum()),
                                "median_rel_pct": float(np.median(rel) * 100), "p95_abs_rel_pct": float(np.percentile(np.abs(rel), 95) * 100),
                                "max_abs_rel_pct": float(np.abs(rel).max() * 100),
                                "max_abs_diff_m3": float(np.abs(d2[:, 1] - d2[:, 2]).max())}
        pd.DataFrame(d2, columns=["sim_time", "grid", "pile_volume_vis"]).to_csv(os.path.join(out, "pile_volume_match.csv"), index=False)

        # 3. height_grid
        hg_path = base + "_heightgrid.csv"
        if os.path.exists(hg_path):
            hg = pd.read_csv(hg_path)
            # エピソード座標系 → world：最初の時刻の刃先で原点を決める（向きは開始時の yaw）
            yaw0 = df["yaw"].iloc[0]
            c, s = np.cos(yaw0), np.sin(yaw0)
            # HeightGridProbe の sim_time は AGX の時計（getTimeStamp）で、格子・ep*.csv の Time.fixedTimeAsDouble と原点が違う。
            # 時計の差 Δ を、刃先が進んだ距離（エピソード座標系の edge_x と、world の刃先の開始からの距離）が合うように 0.02 s 刻みで決める
            he = hg.groupby("sim_time")[["edge_x", "edge_y"]].first()
            run_rows = df[df["phase"].isin(["lowering", "running", "raising"])]
            t_l = run_rows["sim_time"].iloc[0]
            dist_w = np.hypot(df["edge_x"] - run_rows["edge_x"].iloc[0], df["edge_y"] - run_rows["edge_y"].iloc[0]).to_numpy()
            best = None
            for delta in (t_l - he.index[0]) + 0.02 * np.arange(-25, 26):
                tw = he.index.to_numpy() + delta
                dw = np.interp(tw, st, dist_w)
                err = np.nanmean(np.abs(dw - (he["edge_x"].to_numpy() - he["edge_x"].iloc[0])))
                if best is None or err < best[0]:
                    best = (err, delta)
            delta = best[1]
            hg = hg.assign(sim_time=hg["sim_time"] + delta)
            t1 = hg["sim_time"].iloc[0]
            j = int(np.argmin(np.abs(st - t1)))
            e_ep = hg.loc[hg["sim_time"] == t1, ["edge_x", "edge_y"]].iloc[0].to_numpy()
            ox = df["edge_x"].iloc[j] - (e_ep[0] * c - e_ep[1] * s)
            oy = df["edge_y"].iloc[j] - (e_ep[0] * s + e_ep[1] * c)
            d3, dts = [], []
            for t, grp in hg.groupby("sim_time"):
                # 同じ sim_time の格子はない（height_grid は 0.5 s、格子は別の周期）ので、いちばん近い格子（|Δt| ≤ 0.07 s）と、
                # 刃の前の山を除いた点（その間に地形が変わらない所）だけで比べる
                k = int(np.argmin(np.abs(tg - t)))
                if abs(tg[k] - t) > 0.07:
                    continue
                dts.append(abs(tg[k] - t))
                f = interp(z, k)
                wx = ox + grp["x"] * c - grp["y"] * s
                wy = oy + grp["x"] * s + grp["y"] * c
                g = f(np.c_[wx, wy])
                # 刃の前の山（刃先の前 −0.5〜4 m）は 0.06 s の間にも動くので除き、刃先から 1.5 m 以上後ろか 4 m より前の点だけ
                lx_ep = grp["x"] - grp["edge_x"]
                far = (lx_ep <= -1.5) | (lx_ep >= 4.0)
                ok = np.isfinite(g) & np.isfinite(grp["h_vis"]) & far.to_numpy()
                d3.append(np.abs(g[ok] - grp["h_vis"].to_numpy()[ok]))
            d3 = np.concatenate(d3) if d3 else np.array([np.nan])
            r["height_grid"] = {"clock_offset_s": float(delta), "clock_fit_err_m": float(best[0]), "times": len(dts), "max_dt_s": float(max(dts)) if dts else None,
                                "n": int(np.isfinite(d3).sum()), "median_abs_mm": float(np.nanmedian(d3) * 1e3),
                                "p95_abs_mm": float(np.nanpercentile(d3, 95) * 1e3), "max_abs_mm": float(np.nanmax(d3) * 1e3),
                                "origin_world": [float(ox), float(oy)]}

        # 4. 時間の変化（通り道の中央の断面）
        y0 = df["y"].iloc[0]
        lane = np.abs(z["y"] - y0) <= 1.2
        dz = z["elevation"] - z["elevation_initial"][None]
        prof = dz[:, :, lane].mean(axis=2)   # (N, rows)
        run = df[df["phase"] == "running"]
        times = {"start": run["sim_time"].iloc[0], "mid": run["sim_time"].iloc[len(run) // 2], "end": tg[-1]}
        r["profile"] = {}
        for name, t in times.items():
            k = int(np.argmin(np.abs(tg - t)))
            ex = df["edge_x"].iloc[int(np.argmin(np.abs(st - tg[k])))]
            behind = (z["x"] < ex - 0.3) & (z["x"] > df["edge_x"].iloc[0] + 0.5)
            ahead = (z["x"] > ex) & (z["x"] < ex + 2.0)
            r["profile"][name] = {"sim_time": float(tg[k]), "edge_x": float(ex),
                                  "behind_mean_cm": float(prof[k, behind].mean() * 100) if behind.any() else None,
                                  "ahead_max_cm": float(prof[k, ahead].max() * 100) if ahead.any() else None,
                                  "untouched_max_abs_cm": float(np.abs(prof[k, z["x"] > ex + 4.0]).max() * 100)}
        # 走り終わった所がそのまま残るか：raising の始め〜最後の格子で、刃先より後ろの変化
        rs = df[df["phase"] == "raising"]["sim_time"]
        if len(rs):
            k1, k2 = int(np.argmin(np.abs(tg - rs.iloc[0]))), len(tg) - 1
            back = z["x"] < df["edge_x"].iloc[-1] - 3.0
            r["after_raising_change_behind_max_mm"] = float(np.abs(dz[k2][back] - dz[k1][back]).max() * 1e3)
        r["elevation_initial_changed"] = int(z["initial_changed"])
        res[os.path.basename(base)] = r
    print(json.dumps(res, indent=2, ensure_ascii=False))
    with open(os.path.join(out, "terrain_match.json"), "w") as f:
        json.dump(res, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
