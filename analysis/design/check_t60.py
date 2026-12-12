"""
T60：推定の作業の候補（深さ一定 6・9・12 cm、16 m）を距離 L で打ち切り、(c, φ) の同定可能性が目標に届く最短の L* を探す。

置き場所: analysis/design/check_t60.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/design/check_t60.py [--depths d6 d9 d12] [--boot 1000] [--report data/design/t60/report_t60.md]

notes：decisions/2026-12-13_推定の作業の設計の基準.md、handoff/NEXT.md の T60

作り方は T59（analysis/probe/check_t59.py）と同じ：
  - 区切り 0.625 m の平均。チャンネルの組は
      meas ：実機で測れる力（リフト・チルトのシリンダの力＋走行の駆動力）。Σ は基準の sd に雑音の下限
             （drive 0.5・lift 0.3・tilt 0.3 kN、×0.5・1・2）、チャンネル間は基準の相関、区切り間は AR(1)。主。
      force：−F_x・−F_z。Σ は phase1 と同じ（sigma_coeffs・sigma_model、雑音の下限なし）。参考。
  - J は中心差分（check_ident.DESIGN の φ ±10°・c ±1.5 kPa）。F は (φ, c) の2つ（ρ・s は固定）。
  - 判定は §5 の3条件（χ² の p < 0.05、水増し ÷ F < 0.5、信号 ÷ ブートストラップの標準偏差 ≥ 2）。
  - ブートストラップは check_ident_combine.boot_sig と同じ（点ごとに選び直し、J と水増しを求め直す。偏りを引いた標本）。
打ち切り：距離 L（1.25 m おき、と最後の完全な区切りまで）より前の区切りだけを使い、Σ も打ち切った基準から作り直す。
  指令が固定で速度も一定なので、L で打ち切った記録は「L で終わる作業」の記録とみなす（決定）。
行の選び方：settled_cut_rows（走り出しから 1.5 秒を除く）に加えて、実際の刃先の深さが目標の ±1 cm に初めて入った
  時刻より前の行を除く（T58 の規則）。区切りは、全エピソードで欠けのない最初の区切りから使う。
L*：c・φ ともに ○、かつ (c, φ) の2つ同時の φ の下限（範囲比）≤ 0.20 になる最短の L。φ の下限は
  「水増しを引いた F の点推定」と「ブートストラップ（正定値の標本）の 84% 点」の2通り。
"""
import argparse
import glob
import json
import math
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "phase1"))
sys.path.insert(0, os.path.join(HERE, "..", "validation"))
sys.path.insert(0, os.path.join(HERE, "..", "probe"))
import check_ident_combine as cic          # noqa: E402
from check_ident import DESIGN              # noqa: E402
from check_ident_terrain import OBS, boot_terrain, fisher_terrain, terrain_task   # noqa: E402
from check_physics import BIN, settled_cut_rows   # noqa: E402
from check_pilot_phi import sigma_coeffs, sigma_model   # noqa: E402
import check_t59 as t59                     # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
NAMES = ["φ", "c"]
WIDTH = {"φ": 25.0, "c": 30.0}
POINTS = ["base", "phi_m10", "phi_p10", "c_m1p5", "c_p1p5"]
DEPTHS = {"d6": 0.06, "d9": 0.09, "d12": 0.12}
TARGET_PHI = 0.20
PATTERN = "data/design/t60/run_*"
MEAS, FORCE = t59.MEAS, t59.FORCE
GLAB = {"meas": "実機で測れる力", "force": "−F_x・−F_z（参考）"}

cic.NAMES = list(NAMES)
t59.NAMES = list(NAMES)   # make_task・point が使う


# ---------------------------------------------------------------- 読み込み
PREFIX_OVERRIDE = {}   # --phase1-check で d9 を phase1 の flat_cut に置き換える


def records(prefix):
    """(点, CSV のパス, episodes.jsonl の行)。status に関係なく返す"""
    out = []
    pattern = PATTERN
    for k, (pre, pat) in PREFIX_OVERRIDE.items():
        if prefix == f"ex_design_{k}_":
            prefix, pattern = pre, pat
    for d in sorted(glob.glob(os.path.join(WS, pattern))):
        j = os.path.join(d, "episodes.jsonl")
        if not os.path.exists(j):
            continue
        for line in open(j, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            if r["episode_name"].startswith(prefix):
                out.append((r["episode_name"][len(prefix):], os.path.join(d, r["file"]) if r.get("file") else None, r))
    return out


def select_rows(df, target):
    """settled_cut_rows ＋ 実際の深さが目標の ±1 cm に初めて入った時刻から。除いた行の数も返す"""
    rows = settled_cut_rows(df)
    if rows is None:
        return None, 0, math.nan
    run = df[df["phase"] == "running"]
    hit = run[(run["depth"] - run["target_depth"]).abs() < 0.01]["t"]
    t_in = float(hit.iloc[0]) if len(hit) else math.inf
    keep = rows[rows["t"] >= t_in]
    return keep, len(rows) - len(keep), t_in - float(run["t"].iloc[0])


def episode_stats(df, rows):
    run = df[df["phase"] == "running"]
    fw = run[run["cmd_vx"] > 0.05]
    stall = float((fw["v_forward"] < 0.2 * fw["cmd_vx"]).mean()) if len(fw) else math.nan
    dev95 = float(np.percentile(np.abs(rows["depth"] - rows["target_depth"]), 95)) if rows is not None and len(rows) else math.nan
    return dict(stall=stall, dev95=dev95, dist=float(run["distance"].iloc[-1]) if len(run) else math.nan,
                fx_max=float((-run["F_total_x"]).max() / 1e3) if len(run) else math.nan,
                depth_max=float(run["depth"].max()) if len(run) else math.nan)


def load_depth(dkey):
    """点ごと・エピソードごとの区切りの平均（Fx・Fz・drive・lift・tilt と補助の列）"""
    prefix = f"ex_design_{dkey}_"
    eps, info, last = {}, [], {}
    chans = {**FORCE, **{m: v[0] for m, v in MEAS.items()}}
    for pt, path, r in records(prefix):
        if pt not in POINTS:
            continue
        if str(r.get("status")) != "ok" or path is None:
            info.append(dict(pt=pt, status=r.get("status"), dropped=0))
            continue
        df = pd.read_csv(path)
        rows, ndrop, t_in = select_rows(df, DEPTHS[dkey])
        st = episode_stats(df, rows)
        info.append(dict(pt=pt, status="ok", dropped=ndrop, t_in=t_in, **st))
        if rows is None or not len(rows):
            continue
        k = np.floor(rows["distance"] / BIN).astype(int)
        e = {c: f(rows).groupby(k).mean() for c, f in chans.items()}
        e["vol"] = rows["pile_volume_vis_wide"].groupby(k).mean() if "pile_volume_vis_wide" in rows.columns else None
        e["depth"] = rows["depth"].groupby(k).mean()
        eps.setdefault(pt, []).append(e)
        lr = df.iloc[-1]
        y = np.array([lr.get(c, math.nan) for c in OBS], float)
        if not np.isnan(y).any():
            last.setdefault(pt, []).append(y)
    return eps, info, {k: np.array(v) for k, v in last.items()}


def common_bins(eps):
    """全エピソードで欠けのない区切り（連続した範囲）"""
    sets = [set(e["Fx"].dropna().index) for v in eps.values() for e in v]
    common = sorted(set.intersection(*sets))
    b0 = common[0]
    b = b0
    while b + 1 in common:
        b += 1
    return list(range(b0, b + 1))


# ---------------------------------------------------------------- 作業（打ち切り）
def build(eps, bins, group, scale=1.0):
    chans = ["Fx", "Fz"] if group == "force" else list(MEAS)
    X = {k: np.array([np.concatenate([e[c].reindex(bins).to_numpy() for c in chans]) for e in v]) for k, v in eps.items()}
    nb = len(bins)
    if group == "force":
        co = sigma_coeffs(X["base"], nb, bins)
        S = sigma_model(co["sd"], nb, co["ar"], co["r_xz"], bins)
        ar = co["ar"]
    else:
        S, ar = t59.sigma_meas(X["base"], chans, bins, scale)
    T = t59.make_task(X, S, bins, len(chans))
    T["ar"] = ar
    return T


def analyse(T, B, seed=1):
    """(φ, c) の判定・下限・相関。返す値は NAMES の順"""
    F = cic.fisher(T)
    infl = np.array([T["infl"][n] for n in NAMES])
    d = T["d"]
    chi = np.array([F[i, i] / (T["infl"][n] / d) for i, n in enumerate(NAMES)])
    Fs = F - np.diag(infl)
    rng = np.random.default_rng(seed)
    smp = []
    for _ in range(B):
        Fb, ib = cic.boot_sig(T, rng)
        smp.append(Fb - np.diag(ib))
    S = np.array(smp)
    S = S - (S.mean(axis=0) - Fs)
    par = {}
    for i, n in enumerate(NAMES):
        sd = float(np.std(S[:, i, i], ddof=1))
        p = float(stats.chi2.sf(chi[i], d))
        ratio = infl[i] / F[i, i]
        sig = Fs[i, i]
        par[n] = dict(p=p, infl=ratio, sig=sig, ss=sig / sd if sd > 0 else math.nan,
                      ok=bool(p < 0.05 and ratio < 0.5 and sig / sd >= 2))
    pd0 = np.linalg.eigvalsh(Fs).min() > 0
    pdm = np.array([np.linalg.eigvalsh(x).min() > 0 for x in S])
    jb = np.array([np.sqrt(np.diag(np.linalg.inv(x))) for x in S[pdm]]) if pdm.any() else np.empty((0, 2))
    Mi = np.linalg.inv(F)
    return dict(F=F, Fs=Fs, infl=infl, d=d, par=par, pd0=pd0, pdfrac=float(pdm.mean()),
                joint0=np.sqrt(np.diag(np.linalg.inv(Fs))) if pd0 else np.full(2, math.nan),
                q=np.percentile(jb, [16, 50, 84], axis=0) if len(jb) else np.full((3, 2), math.nan),
                corr=Mi[0, 1] / math.sqrt(Mi[0, 0] * Mi[1, 1]),
                cos_sig=F[0, 1] / math.sqrt(Fs[0, 0] * Fs[1, 1]) if Fs[0, 0] > 0 and Fs[1, 1] > 0 else math.nan)


def reach(r, use84):
    ok = r["par"]["c"]["ok"] and r["par"]["φ"]["ok"]
    v = r["q"][2, 0] if use84 else r["joint0"][0]
    return bool(ok and np.isfinite(v) and v <= TARGET_PHI)


def cell(r, n):
    q = r["par"][n]
    return f"{q['p']:.1g} / {q['infl']:.2f} / {q['ss']:.2f} / {'○' if q['ok'] else '×'}"


def jcell(r, i, unit):
    j0 = f"{r['joint0'][i]:.3f}" if r["pd0"] else "正定値でない"
    q = r["q"][:, i]
    return f"{j0}（{q[0]:.3f}〜{q[2]:.3f}）≈ {r['joint0'][i] * unit:.2f}" if r["pd0"] else f"{j0}（{q[0]:.3f}〜{q[2]:.3f}）"


# ---------------------------------------------------------------- 本体
def main():
    ap = argparse.ArgumentParser(description="T60：推定の作業の候補を距離で打ち切って比べる")
    ap.add_argument("--depths", nargs="+", default=list(DEPTHS))
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--boot-scale", type=int, default=500, help="雑音の下限 ×0.5・2 のブートストラップの回数")
    ap.add_argument("--report")
    ap.add_argument("--fig", help="L に対する φ・c の下限の図（PNG）")
    ap.add_argument("--phase1-check", action="store_true",
                    help="スクリプトの確かめ：d9 を phase1 の flat_cut（10 m）の記録に置き換える（L = 10 m が T59 と一致するはず）")
    a = ap.parse_args()
    if a.phase1_check:
        PREFIX_OVERRIDE["d9"] = ("ex_ident_flat_cut_", "data/phase1/flat_cut/run_*")
    out = []
    p = out.append
    p("# T60 推定の作業の候補（深さ一定）を距離 L で打ち切った (c, φ) の同定可能性\n")

    # ---- 1. 範囲の端の土
    p("## 1. 範囲の端の土で実行できるか\n")
    p("失速の行：走行中・前進の指令の行のうち、速度が指令の 2 割未満の割合。深さのずれ：settled_cut_rows の |実際 − 目標| の 95% 点。\n")
    p("| 深さ | 土 | 状態 | 進んだ距離 [m] | 失速の行 | 深さのずれの 95% 点 [cm] | 最大の実際の深さ [cm] | −F_x の最大 [kN] |")
    p("|---|---|---|---|---|---|---|---|")
    for dkey in DEPTHS:
        for soil in ("hard", "soft"):
            for pt, path, r in records(f"ex_design_{dkey}_{soil}"):
                if path is None or str(r.get("status")) != "ok":
                    p(f"| {dkey} | {soil} | {r.get('status')}（{r.get('error', '')}） | | | | | |")
                    continue
                df = pd.read_csv(path)
                rows, _, _ = select_rows(df, DEPTHS[dkey])
                s = episode_stats(df, rows)
                p(f"| {dkey} | {soil} | ok | {s['dist']:.2f} | {s['stall']:.1%} | {s['dev95'] * 100:.2f} | {s['depth_max'] * 100:.1f} | {s['fx_max']:.0f} |")
    p("")

    res, per_bin_info, lastobs, binsets = {}, {}, {}, {}
    for dkey in a.depths:
        eps, info, last = load_depth(dkey)
        if not all(k in eps for k in POINTS):
            p(f"（{dkey}：点がそろっていない。{ {k: len(v) for k, v in eps.items()} }）\n")
            continue
        bins = common_bins(eps)
        binsets[dkey] = bins
        lastobs[dkey] = last
        okn = [i for i in info if i["status"] == "ok"]
        p(f"## 2.{list(DEPTHS).index(dkey) + 1} 深さ {DEPTHS[dkey] * 100:g} cm（{dkey}）の記録\n")
        p(f"- 点ごとの本数：" + "、".join(f"{k} {len(eps[k])}" for k in POINTS)
          + f"。ok でない記録 {len(info) - len(okn)} 本。")
        p(f"- 使う区切り：{bins[0]}〜{bins[-1]}（{bins[0] * BIN:.3f}〜{(bins[-1] + 1) * BIN:.3f} m）。")
        drop = np.array([i["dropped"] for i in okn])
        tin = np.array([i["t_in"] for i in okn])
        p(f"- ±1 cm の規則で除いた行：合計 {drop.sum()}（1本あたり最大 {drop.max()}）。±1 cm に入った時刻（走り出しから）：中央値 {np.median(tin):.2f} 秒、最大 {tin.max():.2f} 秒。")
        st = np.array([i["stall"] for i in okn])
        dv = np.array([i["dev95"] for i in okn])
        p(f"- 失速の行：最大 {st.max():.1%}。深さのずれの 95% 点：中央値 {np.median(dv) * 100:.2f} cm、最大 {dv.max() * 100:.2f} cm（4 cm 超 {int((dv > 0.04).sum())} 本）。\n")

        Ls = [x * 1.25 for x in range(2, 13)]
        Lmax_eff = (bins[-1] + 1) * BIN
        Ls = [L for L in Ls if L <= Lmax_eff + 1e-9]
        if abs(Ls[-1] - Lmax_eff) > 1e-9:
            Ls.append(Lmax_eff)
        res[dkey] = {}
        for g in ("meas", "force"):
            scales = (1.0, 0.5, 2.0) if g == "meas" else (1.0,)
            for sc in scales:
                rows = []
                for L in Ls:
                    bL = [b for b in bins if (b + 1) * BIN <= L + 1e-9]
                    T = build(eps, bL, g, sc)
                    r = analyse(T, a.boot if sc == 1.0 else a.boot_scale)
                    rows.append((L, r))
                res[dkey][(g, sc)] = rows
        # 区切りごとの寄与（L の最大、×1）
        per_bin_info[dkey] = {}
        for g in ("meas", "force"):
            T = build(eps, bins, g)
            nb, nch = len(bins), T["nch"]
            Jm = np.column_stack([T["J"][n] for n in NAMES])
            SJ = T["Sinv"] @ Jm
            C = np.einsum("ki,kj->kij", Jm, SJ)
            C = (C + C.transpose(0, 2, 1)) / 2
            per_bin_info[dkey][g] = (np.array([sum(C[ch * nb + b] for ch in range(nch)) for b in range(nb)]),
                                     np.array([T["infl"][n] for n in NAMES]), nch, T["d"])
        vv = [e["vol"].reindex(bins).to_numpy() for e in eps["base"] if e["vol"] is not None]
        vol = np.nanmean(np.array(vv), axis=0) if vv else np.full(len(bins), math.nan)
        fx = np.nanmean(np.array([e["Fx"].reindex(bins).to_numpy() for e in eps["base"]]), axis=0)
        dep = np.nanmean(np.array([e["depth"].reindex(bins).to_numpy() for e in eps["base"]]), axis=0)
        per_bin_info[dkey]["aux"] = (vol, fx, dep)

    # ---- 3. L ごとの表
    p("## 3. 距離 L で打ち切った (c, φ) の2つ同時\n")
    p("判定のセルは「χ² の p / 水増し ÷ F / 信号 ÷ ブートストラップの標準偏差 / 判定」。下限は範囲比（φ 25°、c 30 kPa）で、"
      "「水増しを引いた F の点推定（正定値の標本の 16〜84%）≈ 物理量（° / kPa）」。相関は F そのままの逆行列から。\n")
    for dkey in res:
        for (g, sc), rows in res[dkey].items():
            if sc != 1.0:
                continue
            p(f"### {dkey}：{GLAB[g]}（雑音の下限 ×1）\n")
            p("| L [m] | 成分 | c | φ | 下限 c | 下限 φ | c–φ の相関 | cos（水増しを引いた対角） | 正定値の標本 | φ ≤ 0.20（点・84%） |")
            p("|---|---|---|---|---|---|---|---|---|---|")
            for L, r in rows:
                p(f"| {L:.3g} | {r['d']} | {cell(r, 'c')} | {cell(r, 'φ')} | {jcell(r, 1, 30)} | {jcell(r, 0, 25)} | {r['corr']:+.2f} | {r['cos_sig']:+.2f} | "
                  f"{r['pdfrac']:.0%} | {'○' if reach(r, False) else '×'}・{'○' if reach(r, True) else '×'} |")
            p("")

    # ---- 4. L*
    p("## 4. 深さごとの L*（c・φ ○ かつ φ の下限 ≤ 0.20 になる最短の L）\n")
    p("「届かない」は L の最大まで届かないこと（括弧内は L の最大での φ の下限：点推定・84% 点）。\n")
    p("| 組 | 雑音の下限 | " + " | ".join(f"{d}：L*（点）" + f" | {d}：L*（84%）" for d in res) + " |")
    p("|---|---|" + "---|---|" * len(res))
    for g in ("meas", "force"):
        for sc in ((1.0, 0.5, 2.0) if g == "meas" else (1.0,)):
            cells = []
            for dkey in res:
                rows = res[dkey][(g, sc)]
                for use84 in (False, True):
                    hit = [L for L, r in rows if reach(r, use84)]
                    Lr = rows[-1][1]
                    if hit:
                        cells.append(f"{hit[0]:.3g} m")
                    else:
                        cells.append(f"届かない（{Lr['joint0'][0]:.3f}・{Lr['q'][2, 0]:.3f}）")
            p(f"| {GLAB[g]} | ×{sc:g} | " + " | ".join(cells) + " |")
    p("")
    p("**参考：最初に c・φ ともに ○ になる L**\n")
    p("| 組 | 雑音の下限 | " + " | ".join(res) + " |")
    p("|---|---|" + "---|" * len(res))
    for g in ("meas", "force"):
        for sc in ((1.0, 0.5, 2.0) if g == "meas" else (1.0,)):
            cells = []
            for dkey in res:
                hit = [L for L, r in res[dkey][(g, sc)] if r["par"]["c"]["ok"] and r["par"]["φ"]["ok"]]
                cells.append(f"{hit[0]:.3g} m" if hit else "なし")
            p(f"| {GLAB[g]} | ×{sc:g} | " + " | ".join(cells) + " |")
    p("")

    # 雑音の下限の倍率ごとの φ の下限
    p("**実機で測れる力：雑音の下限の倍率ごとの φ の下限（点推定）と c・φ の判定**\n")
    for dkey in res:
        p(f"- {dkey}：" + "；".join(
            f"×{sc:g} " + " ".join(f"{L:.3g}:{r['joint0'][0]:.3f}{'' if (r['par']['c']['ok'] and r['par']['φ']['ok']) else '×'}" for L, r in res[dkey][("meas", sc)])
            for sc in (0.5, 1.0, 2.0)))
    p("")

    # ---- 5. 区切りごとの寄与
    p("## 5. 区切りごとの寄与（L の最大、雑音の下限 ×1）\n")
    p("F_ij を成分ごとの J_i,k (Σ⁻¹J_j)_k（対称化）に分け、同じ区切りのチャンネルを足した（T59 §3 と同じ）。対角は水増しを成分に均等に割り当てて引いた値。"
      "累積は区切り 1 からの和を合計で割った値。刃の前の体積は基準の `pile_volume_vis_wide` の区切りの平均。\n")
    for dkey in per_bin_info:
        bins = binsets[dkey]
        vol, fx, dep = per_bin_info[dkey]["aux"]
        p(f"### {dkey}\n")
        p("| 区切り | 距離 [m] | 実際の深さ [cm] | 刃の前の体積 [m³] | −F_x [kN] | 実機：F_φφ | 実機：累積 φ・c | 力：F_φφ | 力：累積 φ・c |")
        p("|---|---|---|---|---|---|---|---|---|")
        cum = {}
        for g in ("meas", "force"):
            M, infl, nch, d = per_bin_info[dkey][g]
            sp = M[:, 0, 0] - infl[0] * nch / d
            sc_ = M[:, 1, 1] - infl[1] * nch / d
            cum[g] = (sp, np.cumsum(sp) / sp.sum(), np.cumsum(sc_) / sc_.sum())
        for i, b in enumerate(bins):
            p(f"| {b} | {b * BIN:.3f}〜{(b + 1) * BIN:.3f} | {dep[i] * 100:.1f} | {vol[i]:.3f} | {fx[i]:.1f} | "
              f"{cum['meas'][0][i]:.2f} | {cum['meas'][1][i]:.0%}・{cum['meas'][2][i]:.0%} | {cum['force'][0][i]:.2f} | {cum['force'][1][i]:.0%}・{cum['force'][2][i]:.0%} |")
        p("")

    # ---- 6. 地形の経路（参考）
    p("## 6. 参考：L の最大での地形の経路の φ を足した値\n")
    p("地形の経路（終わりの3成分 vis_net_pos・vis_net_neg・pile_volume_vis、check_ident_terrain.terrain_task と同じ作り方）の φ の信号を、"
      "力の (c, φ) の F に共通の φ で足した（s・締固めは固定。設計の判定には使わない）。\n")
    p("| 深さ | 組 | 地形の φ の信号 ÷ sd | 力だけの下限 φ | 地形を足した下限 c・φ（点推定） |")
    p("|---|---|---|---|---|")
    for dkey in lastobs:
        X = lastobs[dkey]
        if not all(k in X for k in POINTS):
            continue
        nb = len(X["base"])
        TT = terrain_task(X, ["φ"], (nb - len(OBS) - 2) / (nb - 1))
        tF = float(fisher_terrain(TT, ["φ"])[0, 0] - TT["infl"]["φ"])
        rng = np.random.default_rng(3)
        tb = np.array([float((lambda r: r[0][0, 0] - r[1][0])(boot_terrain(TT, ["φ"], rng))) for _ in range(a.boot)])
        tb = tb - (tb.mean() - tF)
        for g in ("meas", "force"):
            r = res[dkey][(g, 1.0)][-1][1]
            F0 = r["Fs"].copy()
            F0[0, 0] += tF
            j = np.sqrt(np.diag(np.linalg.inv(F0))) if np.linalg.eigvalsh(F0).min() > 0 else [math.nan] * 2
            p(f"| {dkey} | {GLAB[g]} | {tF / np.std(tb, ddof=1):.2f} | {r['joint0'][0]:.3f} | {j[1]:.3f}・{j[0]:.3f} |")
    p("")

    # ---- 7. 照らし合わせ
    if "d9" in res:
        p("## 7. 照らし合わせ：d9 の L = 10 m と T59 の flat_cut\n")
        p("T59（phase1 の flat_cut、深さ 9 cm・10 m、区切り 1〜15）：実機で測れる力 φ の下限 0.265（0.229〜0.357）・c 0.011；力だけ φ 0.231・c 0.011。\n")
        p("| 組 | 使った区切り | 下限 c | 下限 φ | φ の比（T60 ÷ T59） | c–φ の相関 |")
        p("|---|---|---|---|---|---|")
        for g, ref in (("meas", 0.265), ("force", 0.231)):
            for L, r in res["d9"][(g, 1.0)]:
                if abs(L - 10.0) < 1e-9:
                    p(f"| {GLAB[g]} | {binsets['d9'][0]}〜{int(round(L / BIN)) - 1} | {r['joint0'][1]:.3f} | {r['joint0'][0]:.3f} | {r['joint0'][0] / ref:.2f} | {r['corr']:+.2f} |")
        p("")

    text = "\n".join(out)
    print(text)
    if a.fig and res:
        plot_fig(res, a.fig)
    if a.report:
        os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")


# ---------------------------------------------------------------- 図
COLORS = {"d6": "#257de0", "d9": "#f47230", "d12": "#00b894"}   # dataviz の既定のカテゴリの順


def plot_fig(res, path):
    """実機で測れる力（雑音の下限 ×1）の φ・c の下限（点推定と 16〜84%）を L に対して描く。
    塗りの印は c・φ ともに ○、白抜きは ○ でない L。点推定が正定値でない L は帯だけ"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "Noto Sans CJK JP", "font.size": 9,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#9c9c9c", "axes.labelcolor": "#333333",
                         "xtick.color": "#555555", "ytick.color": "#555555"})
    fig, axes = plt.subplots(1, 2, figsize=(8.0, 3.2), constrained_layout=True)
    for ax, i, lab, ylim in ((axes[0], 0, "φ の下限（範囲比）", (0, 1.0)), (axes[1], 1, "c の下限（範囲比）", (0, 0.06))):
        ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)
        ax.set_axisbelow(True)
        for dkey, rr in res.items():
            rows = rr[("meas", 1.0)]
            L = np.array([x[0] for x in rows])
            pt = np.array([x[1]["joint0"][i] for x in rows])
            lo = np.array([x[1]["q"][0, i] for x in rows])
            hi = np.array([x[1]["q"][2, i] for x in rows])
            ok = np.array([x[1]["par"]["c"]["ok"] and x[1]["par"]["φ"]["ok"] for x in rows])
            col = COLORS.get(dkey, "#666666")
            ax.fill_between(L, lo, np.minimum(hi, ylim[1]), color=col, alpha=0.15, linewidth=0)
            ax.plot(L, pt, color=col, linewidth=2, label=f"深さ {DEPTHS[dkey] * 100:g} cm")
            m = np.isfinite(pt)
            ax.scatter(L[m & ok], pt[m & ok], s=36, color=col, edgecolor=col, linewidth=1.5, zorder=3)
            ax.scatter(L[m & ~ok], pt[m & ~ok], s=36, facecolor="white", edgecolor=col, linewidth=1.5, zorder=3)
        if i == 0:
            ax.axhline(TARGET_PHI, color="#555555", linewidth=1, linestyle=(0, (4, 3)))
            ax.text(2.6, TARGET_PHI + 0.015, "目標 0.20", color="#555555", fontsize=8)
        ax.set_ylim(*ylim)
        ax.set_xlim(2, 16.5)
        ax.set_xlabel("削る距離 L [m]")
        ax.set_ylabel(lab)
    axes[0].legend(frameon=False, loc="upper right")
    fig.savefig(path, dpi=200)


if __name__ == "__main__":
    main()
