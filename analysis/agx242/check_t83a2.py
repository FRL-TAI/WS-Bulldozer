"""T83a2：SoilParticleGrowthRate の 0.05 と 0.125 を、現実の挙動への合い方の 4 つの観点で比べる。

dirt_1・ex_design_d12_base、各 15 本（seed 830）：
  gr005  ：data/agx242/t83/growth/gr005/run_*/    （地形のアセットで一時的に 0.05）
  gr0125 ：data/agx242/t83/growth/gr0125/run_*/   （今の値 0.125。T83a の 15 本と同じ設定に、質量の記録を足して回し直した）
  各フォルダの unity/agx242_terrain_mass.csv：Unity の一時スクリプト TerrainMassProbe の出力（0.5 s ごと）
    API：agxTerrain.Terrain.calculateTotalSolidMass / calculateTotalFluidMass / calculateTotalDynamicMass /
         calculateTotalMass / getNumSoilParticles、agxTerrain.Shovel.getSoilAggregateMass(PRIMARY)
走行の距離 2 m ごとに 1 本ずつ平均し、15 本の平均 ± 標準偏差を出す。

観点：
  (1) 質量の収支：地形の質量の合計（calculateTotalMass）の、そのエピソードの running の始めからのずれ [%]。成分（固体・流体・動く土）と
      土塊の質量も並べる。体積：削った量 × s と、刃の前の土（pile_volume_vis_wide）＋横にこぼれた土（side_spill）の差。
      道すじ全体の体積の出入り ΔV_net = vis_net_pos − vis_net_neg と (s − 1)·cut_volume（T25）。
  (2) 刃の前の土：pile_volume_vis_wide と front_soil_mass ÷ (ρ/s) を、D37PXi-24 の排土板の容量 2.13 m³（ISO 9246、幅 3.2 m）と比べる。
  (3) 刃の力：F_total_x を FEE（analysis/pinn/fee.py、McKyes ＋ 上載荷重 Q）で見積もった −F_x と比べる。
      入力：c = label_c、φ = label_phi、ρ = label_rho0、s = label_swell、d = depth、α = blade_alpha_deg（換算 "a"）、w = 2.96 m、δ = 22.62°。
      Q は 2 通り：(Qa) front_soil_mass·g（土塊）、(Qb) pile_volume_vis_wide·(ρ/s)·g（刃の前の土の全体）。
      牽引の上限の目安：運転質量 × g × 0.7〜0.9（カタログの機械質量 9,340 kg、シミュレーションの機体 11,129.7 kg）。
  (4) 山の形：高さのグリッド（0.5 s ごと、running のとき）から、
      前の斜面：中央の帯 |y| ≤ 1.0 m の x ごとの平均の高さ（h_vis − h0）の縦断面で、頂点より前、高さが頂点の 0.2〜0.8 倍の点に
               直線を当てはめた傾きの角度。
      横の斜面：刃先〜前 2 m の x の範囲で、y ごとに高さの最大をとった横断面で、左右それぞれ |y| が 1.0 m より外、
               高さが頂点の 0.2〜0.8 倍の点に直線を当てはめた傾きの角度（左右の平均）。
      安息角（AGX）：φ ＋ deltaReposeAngle（dirt_1 は 39.98° ＋ 0）。

使い方（WSL、~/frl/projects/pinn/.venv）：
  python analysis/agx242/check_t83a2.py > data/agx242/t83/growth/report_t83a2.md
"""
import glob
import json
import math
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "analysis", "screening"))
sys.path.insert(0, os.path.join(ROOT, "analysis", "pinn"))
import heightgrid as hg  # noqa: E402
import torch  # noqa: E402
from fee import fee  # noqa: E402

SETS = {"0.05": "data/agx242/t83/growth/gr005", "0.125": "data/agx242/t83/growth/gr0125",
        "2.37（参考）": "data/design/t61/run_20261213_063229_t61_d12_bpp"}   # T61 の 15 本（AGX 2.37、GrowthRate 0.05。質量の記録はない）
BIN = 2.0
EDGES = np.arange(0.0, 16.0 + 1e-9, BIN)
G = 9.81
W_BLADE = 2.96
CAPACITY = 2.13          # m³、ISO 9246（コマツ D37PXi-24 カタログ、ブレード幅 3,200 mm）
MASS_CAT = 9340.0        # kg、機械質量（同カタログ）
MASS_SIM = 11129.7       # kg、シミュレーションの機体（docs/history.md）
CORE, HALFMIN = 1.0, 1.0


def ok_files(run):
    st = {}
    for line in open(os.path.join(run, "episodes.jsonl")):
        r = json.loads(line)
        st[r.get("file", "")] = (r.get("status"), r.get("episode_index"))
    return st


def slopes(g, h0, ex):
    """前の斜面・横の斜面の角度 [deg]（定義は冒頭）"""
    d = g.assign(dh=g["h_vis"] - h0)
    prof = d[d["y"].abs() <= CORE].groupby("x")["dh"].mean().sort_index()
    win = prof[(prof.index >= ex - 0.5) & (prof.index <= ex + 3.0)]
    front = side = float("nan")
    if len(win) and win.max() > 0.1:
        xp, hp = float(win.idxmax()), float(win.max())
        ah = prof[(prof.index > xp) & (prof.values >= 0.2 * hp) & (prof.values <= 0.8 * hp)]
        if len(ah) >= 2:
            k = np.polyfit(ah.index.to_numpy(), ah.to_numpy(), 1)[0]
            front = math.degrees(math.atan(-k))
    box = d[(d["x"] >= ex) & (d["x"] <= ex + 2.0)]
    cross = box.groupby("y")["dh"].max().sort_index()
    if len(cross) and cross.max() > 0.1:
        hp = float(cross[cross.index.to_series().abs() <= 1.5].max())
        angs = []
        for sgn in (+1, -1):
            c = cross[(sgn * cross.index > HALFMIN) & (cross.values >= 0.2 * hp) & (cross.values <= 0.8 * hp)]
            if len(c) >= 2:
                k = np.polyfit(np.abs(c.index.to_numpy()), c.to_numpy(), 1)[0]
                angs.append(math.degrees(math.atan(-k)))
        if angs:
            side = float(np.mean(angs))
    return front, side


def per_episode(csv, mass):
    d = pd.read_csv(csv).copy()
    rho, s = float(d["label_rho0"].iloc[0]), float(d["label_swell"].iloc[0])
    c, phi = float(d["label_c"].iloc[0]), float(d["label_phi"].iloc[0])
    r = d[(d["phase"] == "running") & (d["distance"] >= 0) & (d["distance"] < EDGES[-1])].copy()
    r["bin"] = np.digitize(r["distance"], EDGES) - 1
    r["pile_mass_vis_wide"] = r["pile_volume_vis_wide"] * rho / s
    r["front_vol_from_agg"] = r["front_soil_mass"] / (rho / s)
    r["dV_net"] = r["vis_net_pos"] - r["vis_net_neg"]
    r["dV_net_expected"] = (s - 1.0) * r["cut_volume"]
    r["cut_x_s"] = r["cut_volume"] * s
    cols = ["front_soil_mass", "pile_volume_vis_wide", "pile_mass_vis_wide", "front_vol_from_agg", "cut_volume", "cut_x_s",
            "dV_net", "dV_net_expected", "pile_vol_terrain", "pile_mass_particle", "dyn_mass_particle_total",
            "F_total_x", "F_sep_x", "F_pen_x", "depth", "blade_alpha_deg"]
    out = r.groupby("bin")[cols].mean()
    out[["F_total_x", "F_sep_x", "F_pen_x"]] /= 1000.0
    # (3) FEE：区間の平均の入力で
    for tag, Q in (("fee_Qa", out["front_soil_mass"] * G), ("fee_Qb", out["pile_mass_vis_wide"] * G)):
        hx, _ = fee(torch.tensor(out["depth"].to_numpy()), torch.tensor(out["blade_alpha_deg"].to_numpy()),
                    torch.zeros(len(out)), c, phi, W_BLADE, rho=rho, s=s, Q=torch.tensor(Q.to_numpy()))
        out[tag] = -hx.numpy()    # 記録の F_total_x と同じ符号（進行と逆向きが負）
    # (1) 質量：走行中（light、0.5 s ごと）の動く土・流体・土塊・粒子の数を距離の区間で平均する。
    #     地形の質量の合計（重い関数）は、機体が止まっている setup の始めと done で読んだ値（full）だけ。エピソードの値として別に返す。
    ep_mass = {}
    if mass is not None and len(mass):
        m = mass.copy()
        m["distance"] = np.interp(m["sim_time"], d["sim_time"], d["distance"], left=np.nan, right=np.nan)
        mr = m[(m["kind"] == "light") & (m["phase"] == "running") & (m["distance"] >= 0) & (m["distance"] < EDGES[-1])].copy()
        if len(mr):
            mr["bin"] = np.digitize(mr["distance"], EDGES) - 1
            out = out.join(mr.groupby("bin")[["dynamic", "fluid", "agg_primary", "n_particles"]].mean())
        full = m[m["kind"] == "full"]
        st0, dn = full[full["phase"] == "setup"], full[full["phase"] == "done"]
        if len(st0) and len(dn):
            a, b = st0.iloc[0], dn.iloc[-1]
            ep_mass = dict(total0=a["total"], d_total=b["total"] - a["total"], d_total_pct=100 * (b["total"] - a["total"]) / a["total"],
                           d_solid=b["solid"] - a["solid"], d_fluid=b["fluid"] - a["fluid"], d_dynamic=b["dynamic"] - a["dynamic"],
                           dyn_done=b["dynamic"], n_part_done=b["n_particles"],
                           cut_mass=float(d.loc[d["phase"] == "running", "cut_volume"].max()) * rho)
    # 横にこぼれた土・山の形（格子の edge_x で区間に分ける。T83a と同じ）
    gpath = csv.replace(".csv", "_heightgrid.csv")
    if os.path.exists(gpath) and os.path.getsize(gpath) > 0:
        grids = hg.load(gpath)
        g0 = next((g for (_, ph, _, _, g) in grids if ph in ("lowering", "running")), None)
        h0 = float(d["ground_h0"].iloc[0]) if "ground_h0" in d else 0.0
        vals = {}
        for (t, ph, ex, ey, g) in grids:
            if ph != "running" or g0 is None:
                continue
            b = int(np.digitize(ex, EDGES) - 1)
            if 0 <= b < len(EDGES) - 1:
                f, sd = slopes(g, h0, ex)
                ft = hg.features(g, h0, ex, g_start=g0)
                vals.setdefault(b, []).append((ft["side_spill"], f, sd, ft["front_angle_deg"], ft["peak_height"]))
        for i, k in enumerate(("side_spill", "slope_front_deg", "slope_side_deg", "front_angle_toe_deg", "peak_height")):
            out[k] = pd.Series({b: float(np.nanmean([v[i] for v in vs])) if np.isfinite([v[i] for v in vs]).any() else np.nan
                                for b, vs in vals.items()})
    out["vol_gap"] = out["cut_x_s"] - (out["pile_volume_vis_wide"] + out.get("side_spill", np.nan))
    return out, (rho, s, c, phi), ep_mass


def collect(folder):
    runs = [os.path.join(ROOT, folder)] if os.path.exists(os.path.join(ROOT, folder, "episodes.jsonl")) \
        else sorted(glob.glob(os.path.join(ROOT, folder, "run_*")))
    mp = os.path.join(ROOT, folder, "unity", "agx242_terrain_mass.csv")
    mass = pd.read_csv(mp) if os.path.exists(mp) else None
    eps, labels, ems = [], set(), []
    for run in runs:
        st = ok_files(run)
        for f in sorted(glob.glob(os.path.join(run, "ep*_ex_design_d12_base.csv"))):
            if not os.path.basename(f).endswith("_ex_design_d12_base.csv"):
                continue
            status, idx = st.get(os.path.basename(f), (None, None))
            if status != "ok":
                continue
            m = None
            if mass is not None:
                # 同じ episode_index の行。読み込み直しごとに 1 本なので、その中で sim_time が記録の範囲にあるもの
                # 同じ episode_index の行（setup の始め〜done）。読み込み直しごとに 1 本で、時計は記録の sim_time と同じ
                m = mass[mass["episode_index"] == idx]
                if m["reloads"].nunique() > 1:          # 回し直しなどで同じ番号が 2 回あれば、記録の時刻に近い方
                    d = pd.read_csv(f, usecols=["sim_time"])
                    rl = m.groupby("reloads")["sim_time"].apply(lambda v: abs(v.min() - d["sim_time"].min())).idxmin()
                    m = m[m["reloads"] == rl]
            o, lab, em = per_episode(f, m)
            eps.append(o)
            labels.add(lab)
            if em:
                ems.append(em)
    return eps, labels, ems


def fmt(v):
    if len(v) == 0:
        return "—"
    m, s = v.mean(), v.std(ddof=1)
    return f"{m:.4g} ± {s:.2g}（{len(v)}）"


def main():
    res, info, emass = {}, {}, {}
    for k, folder in SETS.items():
        eps, labels, ems = collect(folder)
        info[k] = (len(eps), sorted(labels))
        res[k] = pd.concat({i: e for i, e in enumerate(eps)}, names=["ep", "bin"])
        emass[k] = pd.DataFrame(ems)
    print("# T83a2 SoilParticleGrowthRate 0.05 と 0.125（2 m ごと、15 本の平均 ± 標準偏差（本数））\n")
    for k, (n, lab) in info.items():
        print(f"- {k}：{n} 本、(ρ, s, c, φ) = {lab}")
    print(f"- 排土板の容量 {CAPACITY} m³（ISO 9246）。牽引の上限の目安：{MASS_CAT:.0f} kg で {MASS_CAT*G*0.7/1e3:.1f}〜{MASS_CAT*G*0.9/1e3:.1f} kN、"
          f"{MASS_SIM:.0f} kg で {MASS_SIM*G*0.7/1e3:.1f}〜{MASS_SIM*G*0.9/1e3:.1f} kN\n")
    print("## (1) 地形の質量の収支（エピソードごと、setup の始め → done。calculateTotalMass ほか）\n")
    print("| 量 | 0.05 | 0.125 |")
    print("|---|---|---|")
    K2 = ["0.05", "0.125"]
    for q, t in (("total0", "setup の始めの合計 [kg]"), ("d_total", "合計の変化 [kg]"), ("d_total_pct", "合計の変化 [%]"),
                 ("d_solid", "固体の変化 [kg]"), ("d_fluid", "流体の変化 [kg]"), ("d_dynamic", "動く土の変化 [kg]"),
                 ("dyn_done", "done の動く土 [kg]"), ("n_part_done", "done の粒子の数"), ("cut_mass", "削った量 × ρ [kg]")):
        cells = [fmt(emass[k][q]) if q in emass[k] else "—" for k in K2]
        print(f"| {t} | {cells[0]} | {cells[1]} |")
    print()
    qty = [("dynamic", "(1) 走行中の動く土の質量（calculateTotalDynamicMass）[kg]"), ("fluid", "(1) 走行中の流体の質量 [kg]"),
           ("agg_primary", "(1) 土塊の質量（Shovel.getSoilAggregateMass(PRIMARY)）[kg]"), ("n_particles", "(1) 粒子の数"),
           ("cut_x_s", "(1) 削った量 × s [m³]"), ("side_spill", "(1) 横にこぼれた土 [m³]"), ("vol_gap", "(1) 削った量 × s −（刃の前の土 ＋ 横にこぼれた土）[m³]"),
           ("dV_net", "(1) ΔV_net = vis_net_pos − vis_net_neg [m³]"), ("dV_net_expected", "(1) (s − 1)·cut_volume [m³]"),
           ("pile_volume_vis_wide", "(2) 刃の前の土 pile_volume_vis_wide [m³]"), ("front_vol_from_agg", "(2) front_soil_mass ÷ (ρ/s) [m³]"),
           ("front_soil_mass", "(2) front_soil_mass [kg]"),
           ("F_total_x", "(3) F_total_x [kN]"), ("fee_Qa", "(3) FEE、Q = front_soil_mass·g [kN]"), ("fee_Qb", "(3) FEE、Q = pile_volume_vis_wide·(ρ/s)·g [kN]"),
           ("peak_height", "(4) 刃の前の最大の高さ [m]"),
           ("slope_front_deg", "(4) 前の斜面の角度（頂点の 0.2〜0.8 倍の点の直線）[deg]"),
           ("front_angle_toe_deg", "(4) 前の斜面の角度（頂点と裾を結ぶ、heightgrid.features）[deg]"),
           ("slope_side_deg", "(4) 横の斜面の角度 [deg]"),
           ("pile_vol_terrain", "（未解決2）pile_vol_terrain [m³]"), ("pile_mass_particle", "（未解決2）刃の前の粒子の質量 [kg]"),
           ("dyn_mass_particle_total", "（未解決2）地形の空間全体の粒子の質量 [kg]"), ("F_sep_x", "（未解決2）F_sep_x [kN]"),
           ("F_pen_x", "（参考）F_pen_x [kN]"), ("depth", "（参考）depth [m]")]
    for q, title in qty:
        print(f"## {title}\n")
        print("| 区間 [m] | 0.05 | 0.125 | 比 0.05/0.125 | 2.37（参考）| 比 0.125/2.37 |")
        print("|---|---|---|---|---|---|")
        for b in range(len(EDGES) - 1):
            cells, means = [], {}
            for k in SETS:
                cube = res[k]
                v = cube[q].xs(b, level="bin").dropna() if (q in cube and b in cube.index.get_level_values("bin")) else pd.Series(dtype=float)
                means[k] = v.mean() if len(v) else np.nan
                cells.append(fmt(v))
            rat = lambda a, b_: means[a] / means[b_] if np.isfinite(means[b_]) and means[b_] != 0 else np.nan
            print(f"| {EDGES[b]:g}〜{EDGES[b+1]:g} | {cells[0]} | {cells[1]} | {rat('0.05', '0.125'):.3g} | {cells[2]} | {rat('0.125', '2.37（参考）'):.3g} |")
        print()


if __name__ == "__main__":
    main()
