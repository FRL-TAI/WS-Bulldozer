"""
T57-3：高さのグリッドの記録の確認（ex_heightgrid_check_pile_push）。

置き場所: analysis/screening/check_heightgrid.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/screening/check_heightgrid.py 'data/screening/heightgrid_check/run_*' [--report 結果.md] [--figdir 図の置き場所]

確かめること（notes の handoff/NEXT.md T57 の 3.）：
  (a) 開始時の格子で、盛土の位置・高さ・体積が設定どおりか（盛土：刃先から 3〜5 m、|y| ≤ 1.5 m、高さ 0.3 m）
      体積は Σ max(h_vis − h0, 0)·step²（格子全体）を、1.8 m³ と 1.8 m³ × s、記録の pile_vol_terrain_setup と比べる。
  (b) 途中の格子から求めた刃の前の土の体積（heightgrid.box_volume。範囲は V_pile と同じ）が、
      同じ時刻の pile_volume_vis と 10% 以内で合うか（pile_volume_vis ≥ 0.2 m³ の時刻で比べる）。
  (c) 形の特徴量（heightgrid.features）の時間の変化と、終わりの値。
  (d) 開始時と終わりの格子の図（h_vis − h0）。
収集の時間（(e)）は、collect_data のログ・episodes.jsonl から別に比べる。
"""
import argparse
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import heightgrid as HG   # noqa: E402

PILE = dict(x0=3.0, x1=5.0, half=1.5, height=0.3, vol=1.8)


def episodes(paths):
    out = []
    for p in paths:
        for d in sorted(glob.glob(p)):
            j = os.path.join(d, "episodes.jsonl")
            if not os.path.exists(j):
                continue
            for line in open(j, encoding="utf-8"):
                r = json.loads(line) if line.strip() else None
                if r and r.get("record_height_grid"):
                    out.append((r, os.path.join(d, r["file"])))
    return out


def plot(g, h0, title, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    xs, ys, Z = HG.grid_array(g.assign(dh=g["h_vis"] - h0), "dh")
    fig, ax = plt.subplots(figsize=(9, 3.2))
    st = HG.step_of(g)
    im = ax.imshow(Z * 100, origin="lower", cmap="Blues", vmin=0, vmax=max(30, np.nanmax(Z) * 100),
                   extent=[xs[0] - st / 2, xs[-1] + st / 2, ys[0] - st / 2, ys[-1] + st / 2], aspect="equal")
    ex = float(g["edge_x"].iloc[0])
    ax.axvline(ex, color="#444", lw=1, ls="--")
    ax.text(ex, ys[-1] + 0.1, " 刃先", va="bottom", fontsize=8, color="#444")
    ax.set_xlabel("x（前方）[m]")
    ax.set_ylabel("y（左方）[m]")
    ax.set_title(title, fontsize=10)
    cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.02)
    cb.set_label("h_vis − h0 [cm]")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--report")
    ap.add_argument("--figdir")
    a = ap.parse_args()
    try:
        import matplotlib
        from matplotlib import font_manager
        for f in ("Noto Sans CJK JP", "IPAexGothic", "IPAGothic", "TakaoGothic"):
            if any(f == x.name for x in font_manager.fontManager.ttflist):
                matplotlib.rcParams["font.family"] = f
                break
    except ImportError:
        pass
    L = ["# T57 高さのグリッドの確認", ""]
    for r, csv in episodes(a.paths):
        gpath = os.path.splitext(csv)[0] + "_heightgrid.csv"
        ep = pd.read_csv(csv)
        h0 = float(ep["ground_h0"].iloc[0])
        s = float(ep["label_swell"].iloc[0])
        snaps = HG.load(gpath)
        L += [f"## {os.path.basename(csv)}", "",
              f"記録：{len(snaps)} 回分（{r.get('heightgrid_rows')} 行、final {r.get('heightgrid_final')}）、"
              f"格子 {snaps[0][4]['x'].nunique()} × {snaps[0][4]['y'].nunique()} 点、間隔 {HG.step_of(snaps[0][4]):.4f} m。"
              f"最初の記録の phase {snaps[0][1]}、最後 {snaps[-1][1]}。h0 = {h0:.4f} m、s = {s:g}。", ""]
        t0, ph0, ex0, ey0, g0 = snaps[0]
        st = HG.step_of(g0)
        # (a) 開始時の盛土
        d = g0.assign(dh=g0["h_vis"] - h0, dt=g0["h_terrain"] - h0)
        on = d[d["dh"] > 0.02]
        vol_all = float(np.clip(d["dh"], 0, None).sum() * st * st)
        vol_ter = float(np.clip(d["dt"], 0, None).sum() * st * st)
        core = d[(d["x"] > PILE["x0"] + 0.4) & (d["x"] < PILE["x1"] - 0.4) & (d["y"].abs() < PILE["half"] - 0.4)]
        setup = ep["pile_vol_terrain_setup"].dropna()
        L += ["### (a) 開始時の格子の盛土", "",
              "| 量 | 格子 | 設定 |", "|---|---|---|",
              f"| 盛土の範囲 x（h_vis − h0 > 2 cm の点） | {on['x'].min():.3f}〜{on['x'].max():.3f} m | 3.0〜5.0 m |",
              f"| 盛土の範囲 y | {on['y'].min():.3f}〜{on['y'].max():.3f} m | −1.5〜+1.5 m |",
              f"| 高さ（内側の点の中央値・最大） | {core['dh'].median():.4f}・{d['dh'].max():.4f} m | 0.3 m |",
              f"| 体積（粒子を含む高さ、格子全体） | {vol_all:.3f} m³ | 1.8 m³（÷ {vol_all / 1.8:.3f}）、1.8 × s = {1.8 * s:.3f} m³（÷ {vol_all / (1.8 * s):.3f}） |",
              f"| 体積（地形だけの高さ） | {vol_ter:.3f} m³ | 記録の pile_vol_terrain_setup {setup.iloc[0] if len(setup) else float('nan'):.3f} m³ |",
              f"| 刃先の位置 edge_x・edge_y | {ex0:.3f}・{ey0:.3f} m | 0・0 |", ""]
        # (b) pile_volume_vis との照らし合わせ
        rows = []
        # 時刻の基準：エピソードの CSV の sim_time（blade_state）と格子の sim_time（AGX の getTimeStamp）は基準が違う。
        # 両方の最初の記録が lowering の始まりなので、その差で格子の時刻を CSV の時刻に直す。
        # 合っているかは、刃先の進み（CSV の edge_x・edge_y の開始からの距離 と 格子の edge_x）の差で確かめる
        off = float(ep["sim_time"].iloc[0]) - t0
        tt = ep["sim_time"].to_numpy()
        e0 = ep[["edge_x", "edge_y"]].iloc[0].to_numpy()
        for t, ph, ex, ey, g in snaps:
            i = int(np.argmin(np.abs(tt - (t + off))))
            row = ep.iloc[i]
            adv = float(np.hypot(*(row[["edge_x", "edge_y"]].to_numpy() - e0)))
            back = float(row.get("pile_back_offset", 0.5))
            if not np.isfinite(back):
                back = 0.5
            bv = HG.box_volume(g, h0, ex, back=back)
            bv_m = HG.box_volume(g, h0, ex, back=back - HG.step_of(g) / 2)   # 後ろの端を半マス前へ
            bv_p = HG.box_volume(g, h0, ex, back=back + HG.step_of(g) / 2)   # 後ろの端を半マス後ろへ
            bw = HG.box_volume(g, h0, ex, back=1.0, front=3.0, half=2.0)     # pile_volume_vis_wide と同じ範囲
            near = ep[np.abs(tt - (t + off)) <= 0.25]                         # 前後 0.25 秒の記録の行
            f = HG.features(g, h0, ex, g0, back=back)
            rows.append(dict(t=t, phase=ph, edge_x=ex, dt_row=abs(tt[i] - (t + off)), edge_gap=abs(adv - ex), grid=bv, grid_m=bv_m, grid_p=bv_p, vis=float(row.get("pile_volume_vis", np.nan)), vis_sd=float(near["pile_volume_vis"].std()),
                             grid_wide=bw, vis_wide=float(row.get("pile_volume_vis_wide", np.nan)), vis_wide_sd=float(near["pile_volume_vis_wide"].std()), **f))
        R = pd.DataFrame(rows)
        R["rel"] = (R["grid"] - R["vis"]) / R["vis"]
        sel = R[(R["vis"] >= 0.2) & R["phase"].isin(["running", "raising"])]
        L += ["### (b) 刃の前の土の体積と pile_volume_vis", "",
              f"比べた時刻：{len(sel)} 回（pile_volume_vis ≥ 0.2 m³、running・raising）。時刻の基準の差 {off:.3f} s で格子の時刻を直した。"
              f"記録の行との時刻の差は最大 {R['dt_row'].max() * 1000:.0f} ms、刃先の進みの差（CSV − 格子）は最大 {R['edge_gap'].max() * 100:.1f} cm。", "",
              f"| 相対差 (格子 − vis)/vis | 中央値 {sel['rel'].median():+.3f} | |相対差| の 95% 点 {np.percentile(sel['rel'].abs(), 95):.3f} | 最大 {sel['rel'].abs().max():.3f} | 10% 以内の割合 {np.mean(sel['rel'].abs() <= 0.10):.0%} |",
              "|---|---|---|---|---|", ""]
        R["rel_wide"] = (R["grid_wide"] - R["vis_wide"]) / R["vis_wide"]
        sw = R[(R["vis_wide"] >= 0.2) & R["phase"].isin(["running", "raising", "done"])]
        lo, hi = np.minimum(sel["grid_m"], sel["grid_p"]), np.maximum(sel["grid_m"], sel["grid_p"])
        band = np.mean((sel["vis"] >= lo - 0.1 * sel["vis"]) & (sel["vis"] <= hi + 0.1 * sel["vis"]))
        last = R.iloc[-1]
        L += ["差の原因の確かめ：", "",
              f"- 後ろの端（排土板の上端の位置）を半マス（{HG.step_of(g0) / 2:.3f} m）前後に動かすと、格子の体積は中央値で "
              f"{np.median(np.abs(sel['grid_p'] - sel['grid_m'])):.2f} m³ 変わる（境界が排土板に押し付けられた最も高い土を通るため）。"
              f"pile_volume_vis が、この幅 ±10% に入る時刻は {band:.0%}。",
              f"- pile_volume_vis 自体の、前後 0.25 秒の記録の行の標準偏差は中央値 {sel['vis_sd'].median():.2f} m³（値の {np.median(sel['vis_sd'] / sel['vis']):.0%}）。",
              f"- 境界が排土板にかからない pile_volume_vis_wide の範囲（刃先の後ろ 1 m〜前 3 m、±2 m）で比べると、"
              f"相対差の中央値 {sw['rel_wide'].median():+.3f}、10% 以内 {np.mean(sw['rel_wide'].abs() <= 0.10):.0%}、"
              f"|相対差| の 95% 点 {np.percentile(sw['rel_wide'].abs(), 95):.3f}（{len(sw)} 回）。"
              f"pile_volume_vis_wide の前後 0.25 秒の標準偏差は中央値 {sw['vis_wide_sd'].median():.2f} m³。",
              f"- 止まっている最後の記録（{last.phase}）：格子 {last.grid_wide:.3f} m³、pile_volume_vis_wide {last.vis_wide:.3f} m³"
              f"（相対差 {last.rel_wide:+.3f}、前後 0.25 秒の標準偏差 {last.vis_wide_sd:.3f}）。", ""]
        # (c) 形の特徴量
        pick = R.iloc[np.unique(np.linspace(0, len(R) - 1, 8).round().astype(int))]
        L += ["### (c) 形の特徴量（抜き出し）", "",
              "| t [s] | phase | 刃先 x [m] | 格子の体積 [m³] | pile_volume_vis [m³] | 最大の高さ [m] | 前面の傾き [-]（角度） | 頂点 x・裾 x [m] | 横にこぼれた土 [m³]（左・右） | 横の増えの最大 [m] |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for _, q in pick.iterrows():
            L.append(f"| {q.t:.1f} | {q.phase} | {q.edge_x:.2f} | {q.grid:.3f} | {q.vis:.3f} | {q.peak_height:.3f} | {q.front_slope:.3f}（{q.front_angle_deg:.1f}°） | "
                     f"{q.peak_x:.2f}・{q.toe_x:.2f} | {q.side_spill:.3f}（{q.side_spill_left:.3f}・{q.side_spill_right:.3f}） | {q.side_spill_max:.3f} |")
        L.append("")
        if a.figdir:
            os.makedirs(a.figdir, exist_ok=True)
            base = os.path.splitext(os.path.basename(csv))[0]
            plot(g0, h0, f"開始時の格子（t = {t0:.1f} s、{ph0}）", os.path.join(a.figdir, f"{base}_start.png"))
            t1, ph1, ex1, ey1, g1 = snaps[-1]
            plot(g1, h0, f"終わりの格子（t = {t1:.1f} s、{ph1}）", os.path.join(a.figdir, f"{base}_end.png"))
            L += [f"図：{base}_start.png、{base}_end.png", ""]
    txt = "\n".join(L)
    print(txt)
    if a.report:
        open(a.report, "w", encoding="utf-8").write(txt + "\n")


if __name__ == "__main__":
    main()
