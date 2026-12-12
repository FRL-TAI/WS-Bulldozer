"""
T61：地形を観測に入れ、10 m 未満で推定の作業（深さ一定の地山の切削）を判定し直す。

置き場所: analysis/design/check_t61.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/design/check_t61.py [--depths d6 d9 d12] [--boot 1000] \
      [--report data/design/t61/report_t61.md] [--fig data/design/t61/fig_t61_L.png]

notes：decisions/2026-12-13_地山の量を既知とし地形を観測に入れる.md、
       decisions/2026-12-13_推定の作業の距離を10m未満とし設計の基準を改める.md、handoff/NEXT.md の T61

記録：T60（data/design/t60/run_*、d6・d9）と T61（data/design/t61/run_*、d12）。行の選び方・区切り・力の Σ と J は
check_t60.py と同じ（check_t60 の関数をそのまま使う）。推定の対象は (φ, c)。ρ・s・締固めは固定。

地形の観測（打ち切った作業）：時系列の vis_net_pos・vis_net_neg・pile_volume_vis_wide の、L で終わる区切り
（L − 0.625 m 〜 L）の平均（3成分）。Σ（3×3）は基準の標本共分散に雑音の下限（体積 0.01 m³・0.01 m³・山 5 L、
T55 の表）の2乗を対角に足したもの。Σ⁻¹ に (n − d − 2)/(n − 1) を掛ける（phase1 §8.7 と同じ補正）。
J は中心差分で、c・φ の両方の列を持つ。

組み合わせ：力と地形の F は独立とみなして足す（同じエピソードから取るが、雑音の相関は入れない）。
  判定（§5 の3条件）：χ² は作業（力・地形）ごとに足し、自由度も足す。水増し ÷ F は足した値の比。
  信号 ÷ 標準偏差は、点ごとにエピソードを選び直すブートストラップ（力と地形で同じエピソードを選ぶ）で求める。
  ブートストラップの標本は偏り（標本の平均 − 点推定）を引いてから、幅・正定値の割合を求める（T21・T60 と同じ）。

チャンネルの組：
  主  meas+terr：実機で測れる力＋地形（力の雑音の下限 ×0.5・1・2）
  参考 meas：実機で測れる力だけ（T60 と同じ値になる）／force+terr：−F_x・−F_z＋地形／terr：地形だけ／
       meas+terrφ：実機で測れる力＋地形の φ の列だけ（T60 の参考値と同じ考え方。地形の c の列を 0 にする）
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
sys.path.insert(0, HERE)
import check_t60 as t60                      # noqa: E402  （phase1・probe のパスもここで通る）
from check_ident import DESIGN               # noqa: E402
from check_ident_terrain import load_episodes as p1_terrain_episodes   # noqa: E402
import check_ident_terrain as cit            # noqa: E402
from check_physics import BIN                # noqa: E402

WS = t60.WS
NAMES = ["φ", "c"]
POINTS = t60.POINTS
DEPTHS = t60.DEPTHS
TARGET_PHI = 0.20
L_MAX = 10.0                                  # L < 10 m（決定）
PATTERNS = ["data/design/t60/run_*", "data/design/t61/run_*"]
TOBS = ["vis_net_pos", "vis_net_neg", "pile_volume_vis_wide"]
TFLOOR = np.array([0.01, 0.01, 0.005])        # m³（T55 の表）
EXCLUDE_DEV = None                            # --exclude-dev：9.375 m までの深さのずれの 95% 点がこれを超える記録を除く（確かめ用）
GROUPS = {
    "meas+terr": "実機で測れる力＋地形（主）",
    "meas": "実機で測れる力だけ",
    "force+terr": "−F_x・−F_z＋地形",
    "terr": "地形だけ",
    "meas+terrφ": "実機で測れる力＋地形の φ の列だけ",
}


# ---------------------------------------------------------------- 読み込み
def records(prefix):
    out = []
    for pat in PATTERNS:
        for d in sorted(glob.glob(os.path.join(WS, pat))):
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


def load_depth(dkey):
    """点ごと・エピソードごとの区切りの平均（力のチャンネル・地形の3成分）と、エピソードの終わりの地形の3成分"""
    prefix = f"ex_design_{dkey}_"
    eps, info = {}, []
    chans = {**t60.FORCE, **{m: v[0] for m, v in t60.MEAS.items()}}
    for pt, path, r in records(prefix):
        if pt not in POINTS:
            continue
        if str(r.get("status")) != "ok" or path is None:
            info.append(dict(pt=pt, status=r.get("status"), dropped=0))
            continue
        df = pd.read_csv(path)
        rows, ndrop, t_in = t60.select_rows(df, DEPTHS[dkey])
        st = t60.episode_stats(df, rows)
        info.append(dict(pt=pt, status="ok", dropped=ndrop, t_in=t_in, **st))
        if rows is None or not len(rows):
            continue
        rr = rows[rows["distance"] <= 9.375 + 1e-9]
        if EXCLUDE_DEV is not None and float(np.percentile(np.abs(rr["depth"] - rr["target_depth"]), 95)) > EXCLUDE_DEV:
            info[-1]["excluded"] = True
            continue
        k = np.floor(rows["distance"] / BIN).astype(int)
        e = {c: f(rows).groupby(k).mean() for c, f in chans.items()}
        for c in TOBS:
            e[c] = rows[c].groupby(k).mean()
        e["depth"] = rows["depth"].groupby(k).mean()
        e["end"] = np.array([df.iloc[-1][c] for c in TOBS], float)
        eps.setdefault(pt, []).append(e)
    return eps, info


def common_bins(eps):
    sets = [set(e["Fx"].dropna().index) & set(e[TOBS[0]].dropna().index) for v in eps.values() for e in v]
    common = sorted(set.intersection(*sets))
    b = common[0]
    while b + 1 in common:
        b += 1
    return list(range(common[0], b + 1))


# ---------------------------------------------------------------- 作業
def task_from(X, S, cH=1.0, mask=(1.0, 1.0)):
    """X：点 → (本数, 成分)。Σ⁻¹ に cH を掛ける。mask は (φ, c) の列を使うか（0 なら J の列を 0 にする）"""
    Sinv_raw = np.linalg.inv(S)
    Sinv = Sinv_raw * cH
    d = S.shape[0]
    nrep = {k: len(v) for k, v in X.items()}
    mean = {k: v.mean(axis=0) for k, v in X.items()}
    trk = {}
    for k, x in X.items():
        r = x - mean[k]
        trk[k] = float(np.einsum("ij,jk,ik->i", r, Sinv, r).mean()) * len(x) / (len(x) - 1)   # c_H·tr(Σ⁻¹S_k)
    m = np.asarray(mask, float)
    J = {n: m[i] * sum(wt * mean[k] for k, wt in DESIGN[n][1].items()) for i, n in enumerate(NAMES)}
    infl = {n: m[i] * sum(wt ** 2 * trk[k] / nrep[k] for k, wt in DESIGN[n][1].items()) for i, n in enumerate(NAMES)}
    return dict(X=X, S=S, Sinv=Sinv, Sinv_raw=Sinv_raw, cH=cH, d=d, J=J, infl=infl, mask=m, nrep=nrep)


def force_task(eps, bins, group, scale):
    """check_t60.build と同じ Σ・J（打ち切った基準から Σ を作り直す）"""
    T = t60.build(eps, bins, group, scale)
    return task_from(T["X"], T["S"])


def terrain_task(eps, b, use_end=False, mask=(1.0, 1.0), floor=True):
    """区切り b の平均（use_end なら終わりの行）の3成分"""
    X = {k: np.array([e["end"] if use_end else np.array([e[c].get(b, math.nan) for c in TOBS]) for e in v]) for k, v in eps.items()}
    return terrain_task_X(X, mask, floor)


def terrain_task_X(X, mask=(1.0, 1.0), floor=True):
    n = len(X["base"])
    d = X["base"].shape[1]
    S = np.cov(X["base"], rowvar=False) + (np.diag(TFLOOR ** 2) if floor else 0)
    return task_from(X, S, (n - d - 2) / (n - 1), mask)


def fisher(T, J=None):
    Jm = np.column_stack([(J or T["J"])[n] for n in NAMES])
    return Jm.T @ T["Sinv"] @ Jm


def boot_once(Ts, rng):
    """点ごとにエピソードを1回選び直し、すべての作業（力・地形）に同じ選び方を使う。水増しを引いた F の和を返す"""
    need = sorted({k for n in NAMES for k in DESIGN[n][1]})
    idx = {k: rng.integers(0, Ts[0]["nrep"][k], Ts[0]["nrep"][k]) for k in need}
    tot = np.zeros((2, 2))
    for T in Ts:
        mb, tr = {}, {}
        for k in need:
            Xk = T["X"][k][idx[k]]
            mb[k] = Xk.mean(axis=0)
            r = Xk - mb[k]
            nk = len(Xk)
            tr[k] = float(np.einsum("ij,jk,ik->i", r, T["Sinv"], r).mean()) * nk / (nk - 1)
        Jm = np.column_stack([T["mask"][i] * sum(wt * mb[k] for k, wt in DESIGN[n][1].items()) for i, n in enumerate(NAMES)])
        infl = np.array([T["mask"][i] * sum(wt ** 2 * tr[k] / len(T["X"][k]) for k, wt in DESIGN[n][1].items()) for i, n in enumerate(NAMES)])
        tot += Jm.T @ T["Sinv"] @ Jm - np.diag(infl)
    return tot


def analyse(Ts, B, seed=1):
    Fs_each = [fisher(T) - np.diag([T["infl"][n] for n in NAMES]) for T in Ts]
    F = sum(fisher(T) for T in Ts)
    infl = np.array([sum(T["infl"][n] for T in Ts) for n in NAMES])
    Fs = F - np.diag(infl)
    chi = np.zeros(2)
    dof = np.zeros(2)
    for T in Ts:
        FT = fisher(T)
        for i, n in enumerate(NAMES):
            if T["mask"][i] and T["infl"][n] > 0:
                chi[i] += FT[i, i] / (T["infl"][n] / T["d"])
                dof[i] += T["d"]
    rng = np.random.default_rng(seed)
    S = np.array([boot_once(Ts, rng) for _ in range(B)])
    S = S - (S.mean(axis=0) - Fs)
    par = {}
    for i, n in enumerate(NAMES):
        sd = float(np.std(S[:, i, i], ddof=1))
        p = float(stats.chi2.sf(chi[i], dof[i])) if dof[i] else math.nan
        ratio = infl[i] / F[i, i] if F[i, i] > 0 else math.nan
        sig = Fs[i, i]
        ss = sig / sd if sd > 0 else math.nan
        par[n] = dict(p=p, infl=ratio, sig=sig, ss=ss, ok=bool(p < 0.05 and ratio < 0.5 and ss >= 2))
    pd0 = np.linalg.eigvalsh(Fs).min() > 0
    pdm = np.array([np.linalg.eigvalsh(x).min() > 0 for x in S])
    jb = np.array([np.sqrt(np.diag(np.linalg.inv(x))) for x in S[pdm]]) if pdm.any() else np.empty((0, 2))
    Mi = np.linalg.inv(F)
    return dict(F=F, Fs=Fs, Fs_each=Fs_each, par=par, pd0=pd0, pdfrac=float(pdm.mean()),
                d=int(sum(T["d"] for T in Ts)),
                joint0=np.sqrt(np.diag(np.linalg.inv(Fs))) if pd0 else np.full(2, math.nan),
                q=np.percentile(jb, [16, 50, 84], axis=0) if len(jb) else np.full((3, 2), math.nan),
                corr=Mi[0, 1] / math.sqrt(Mi[0, 0] * Mi[1, 1]))


def both_ok(r):
    return r["par"]["c"]["ok"] and r["par"]["φ"]["ok"]


def reach(r, use84):
    v = r["q"][2, 0] if use84 else r["joint0"][0]
    return bool(both_ok(r) and np.isfinite(v) and v <= TARGET_PHI)


def cell(r, n):
    q = r["par"][n]
    return f"{q['p']:.1g} / {q['infl']:.2f} / {q['ss']:.2f} / {'○' if q['ok'] else '×'}"


def jcell(r, i):
    q = r["q"][:, i]
    j0 = f"{r['joint0'][i]:.3f}" if r["pd0"] else "正定値でない"
    return f"{j0}（{q[0]:.3f}〜{q[2]:.3f}）"


# ---------------------------------------------------------------- 本体
def main():
    ap = argparse.ArgumentParser(description="T61：地形を観測に入れ、10 m 未満で推定の作業を判定し直す")
    ap.add_argument("--depths", nargs="+", default=list(DEPTHS))
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--boot-ref", type=int, default=500, help="参考の組・雑音の下限 ×0.5・2 のブートストラップの回数")
    ap.add_argument("--report")
    ap.add_argument("--fig")
    ap.add_argument("--exclude-dev", type=float, help="確かめ用：9.375 m までの深さのずれの 95% 点がこの値 [m] を超える記録を除く")
    a = ap.parse_args()
    global EXCLUDE_DEV
    EXCLUDE_DEV = a.exclude_dev
    out = []
    p = out.append
    p("# T61 地形を観測に入れた (c, φ) の同定可能性（深さ一定、L < 10 m）\n")
    p(f"地形の観測：{', '.join(TOBS)} の、L で終わる区切りの平均。Σ は基準の標本共分散 ＋ 雑音の下限（{', '.join(f'{x:g}' for x in TFLOOR)} m³）の2乗、"
      "Σ⁻¹ に (n − 5)/(n − 1)。力は check_t60.py と同じ。力と地形の F は独立とみなして足し、ブートストラップは同じエピソードを選び直す。"
      "判定のセルは「χ² の p / 水増し ÷ F / 信号 ÷ 標準偏差 / 判定」。下限は範囲比（φ 25°、c 30 kPa）で、点推定（正定値の標本の 16〜84%）。\n")

    # ---- 1. 範囲の端の土（L < 10 m の区間）
    p("## 1. 範囲の端の土：走行距離 9.375 m までの区間\n")
    p("失速の行・深さのずれの 95% 点は check_t60.py と同じ定義で、刃先の走行距離 ≤ 9.375 m の行に限った（括弧内は 16 m までの値、T60）。\n")
    p("| 深さ | 土 | 失速の行 | 深さのずれの 95% 点 [cm] | 最大の実際の深さ [cm] |")
    p("|---|---|---|---|---|")
    edge_ok = {}
    for dkey in DEPTHS:
        oks = []
        for soil in ("hard", "soft"):
            for pt, path, r in records(f"ex_design_{dkey}_{soil}"):
                if path is None or str(r.get("status")) != "ok":
                    continue
                df = pd.read_csv(path)
                rows, _, _ = t60.select_rows(df, DEPTHS[dkey])
                full = t60.episode_stats(df, rows)
                Lc = 9.375
                rr = rows[rows["distance"] <= Lc]
                run = df[(df["phase"] == "running") & (df["distance"] <= Lc)]
                fw = run[run["cmd_vx"] > 0.05]
                stall = float((fw["v_forward"] < 0.2 * fw["cmd_vx"]).mean())
                dev = float(np.percentile(np.abs(rr["depth"] - rr["target_depth"]), 95))
                oks.append(dev <= 0.04)
                p(f"| {dkey} | {soil} | {stall:.1%}（{full['stall']:.1%}） | {dev * 100:.2f}（{full['dev95'] * 100:.2f}） | {rr['depth'].max() * 100:.1f}（{full['depth_max'] * 100:.1f}） |")
        edge_ok[dkey] = bool(oks) and all(oks)
    p("\n95% 点 ≤ 4 cm：" + "、".join(f"{k} {'満たす' if v else '満たさない'}" for k, v in edge_ok.items()) + "\n")

    res, binsets, epss = {}, {}, {}
    Ls_main = [round(x * BIN, 4) for x in range(4, 16)]     # 2.5〜9.375 m
    for dkey in a.depths:
        eps, info = load_depth(dkey)
        if not all(k in eps for k in POINTS):
            p(f"（{dkey}：点がそろっていない。{ {k: len(v) for k, v in eps.items()} }）\n")
            continue
        bins = common_bins(eps)
        binsets[dkey], epss[dkey] = bins, eps
        okn = [i for i in info if i["status"] == "ok"]
        Lend = (bins[-1] + 1) * BIN
        Ls = Ls_main + [10.0, Lend]
        p(f"## 2.{list(DEPTHS).index(dkey) + 1} 深さ {DEPTHS[dkey] * 100:g} cm（{dkey}）の記録\n")
        p("- 点ごとの本数：" + "、".join(f"{k} {len(eps[k])}" for k in POINTS) + f"。ok でない記録 {len(info) - len(okn)} 本。")
        drop = np.array([i["dropped"] for i in okn])
        dv = np.array([i["dev95"] for i in okn])
        st = np.array([i["stall"] for i in okn])
        p(f"- 使う区切り：{bins[0]}〜{bins[-1]}。±1 cm の規則で除いた行：合計 {drop.sum()}。失速の行：最大 {st.max():.1%}。"
          f"深さのずれの 95% 点：中央値 {np.median(dv) * 100:.2f} cm、最大 {dv.max() * 100:.2f} cm（4 cm 超 {int((dv > 0.04).sum())} 本）。\n")
        res[dkey] = {}
        for L in Ls:
            bL = [b for b in bins if (b + 1) * BIN <= L + 1e-9]
            bend = bL[-1]
            Tt = terrain_task(eps, bend)
            Ttphi = terrain_task(eps, bend, mask=(1.0, 0.0))
            for sc in (1.0, 0.5, 2.0):
                Tm = force_task(eps, bL, "meas", sc)
                res[dkey][("meas+terr", sc, L)] = analyse([Tm, Tt], a.boot if sc == 1.0 else a.boot_ref)
                if sc == 1.0:
                    res[dkey][("meas", sc, L)] = analyse([Tm], a.boot_ref)
                    res[dkey][("meas+terrφ", sc, L)] = analyse([Tm, Ttphi], a.boot_ref)
            Tf = force_task(eps, bL, "force", 1.0)
            res[dkey][("force+terr", 1.0, L)] = analyse([Tf, Tt], a.boot_ref)
            res[dkey][("terr", 1.0, L)] = analyse([Tt], a.boot_ref)
        res[dkey]["Ls"] = Ls

    # ---- 3. L ごとの表
    p("## 3. 距離 L ごとの (c, φ) の2つ同時\n")
    p("L は 2.5〜9.375 m（候補）と、参考の 10 m・最後の完全な区切り（16.25 m）。「力の割合」は、水増しを引いた F_φφ のうち力の作業の分（地形を足す組だけ）。\n")
    for dkey in res:
        for g in GROUPS:
            p(f"### {dkey}：{GROUPS[g]}（雑音の下限 ×1）\n")
            p("| L [m] | 成分 | c | φ | 下限 c | 下限 φ | c–φ の相関 | 正定値の標本 | F_φφ の力の割合 | φ ≤ 0.20（点・84%） |")
            p("|---|---|---|---|---|---|---|---|---|---|")
            for L in res[dkey]["Ls"]:
                r = res[dkey][(g, 1.0, L)]
                share = r["Fs_each"][0][0, 0] / r["Fs"][0, 0] if len(r["Fs_each"]) == 2 and r["Fs"][0, 0] > 0 else math.nan
                p(f"| {L:.4g} | {r['d']} | {cell(r, 'c')} | {cell(r, 'φ')} | {jcell(r, 1)} | {jcell(r, 0)} | {r['corr']:+.2f} | {r['pdfrac']:.0%} | "
                  f"{'' if math.isnan(share) else f'{share:.0%}'} | {'○' if reach(r, False) else '×'}・{'○' if reach(r, True) else '×'} |")
            p("")

    # ---- 4. L*
    p("## 4. 深さごとの L*（c・φ ○ かつ φ の下限 ≤ 0.20 になる最短の L < 10 m）\n")
    p("「届かない」は 9.375 m まで届かないこと（括弧内は 9.375 m での φ の下限：点推定・84% 点）。"
      "「以降」は、その L から 9.375 m までのすべての L で届く最短の L（点推定）。\n")
    p("| 組 | 力の雑音の下限 | " + " | ".join(f"{d}：L*（点） | {d}：L*（84%） | {d}：以降（点）" for d in res) + " |")
    p("|---|---|" + "---|---|---|" * len(res))
    rows4 = [("meas+terr", 1.0), ("meas+terr", 0.5), ("meas+terr", 2.0), ("meas", 1.0), ("force+terr", 1.0), ("terr", 1.0), ("meas+terrφ", 1.0)]
    for g, sc in rows4:
        cells = []
        for dkey in res:
            for use84 in (False, True):
                hit = [L for L in Ls_main if reach(res[dkey][(g, sc, L)], use84)]
                r9 = res[dkey][(g, sc, Ls_main[-1])]
                cells.append(f"{hit[0]:.4g} m" if hit else f"届かない（{r9['joint0'][0]:.3f}・{r9['q'][2, 0]:.3f}）")
            flags = [reach(res[dkey][(g, sc, L)], False) for L in Ls_main]
            after = [L for i, L in enumerate(Ls_main) if all(flags[i:])]
            cells.append(f"{after[0]:.4g} m" if after else "—")
        p(f"| {GROUPS[g]} | ×{sc:g} | " + " | ".join(cells) + " |")
    p("")
    p("**最初に c・φ ともに ○ になる L（L < 10 m）**\n")
    p("| 組 | 力の雑音の下限 | " + " | ".join(res) + " |")
    p("|---|---|" + "---|" * len(res))
    for g, sc in rows4:
        cells = []
        for dkey in res:
            hit = [L for L in Ls_main if both_ok(res[dkey][(g, sc, L)])]
            cells.append(f"{hit[0]:.4g} m" if hit else "なし")
        p(f"| {GROUPS[g]} | ×{sc:g} | " + " | ".join(cells) + " |")
    p("")
    p("**主の組：力の雑音の下限の倍率ごとの φ の下限（点推定。× は c・φ のどちらかが ○ でない）**\n")
    for dkey in res:
        p(f"- {dkey}：" + "；".join(
            f"×{sc:g} " + " ".join(f"{L:.4g}:{res[dkey][('meas+terr', sc, L)]['joint0'][0]:.3f}{'' if both_ok(res[dkey][('meas+terr', sc, L)]) else '×'}" for L in Ls_main)
            for sc in (0.5, 1.0, 2.0)))
    p("")

    # ---- 5. 地形の c の列の効き
    p("## 5. 地形の c の列を入れた効き（主の組 − 地形の φ の列だけ、雑音の下限 ×1）\n")
    p("| 深さ | L [m] | 地形の J_c/J_φ（白色化した cos） | 下限 c（c の列あり・なし） | 下限 φ（あり・なし） | c–φ の相関（あり・なし） | 判定 c・φ（あり・なし） |")
    p("|---|---|---|---|---|---|---|")
    for dkey in res:
        eps = epss[dkey]
        for L in (Ls_main[0], 5.0, 7.5, Ls_main[-1]):
            bL = [b for b in binsets[dkey] if (b + 1) * BIN <= L + 1e-9]
            Tt = terrain_task(eps, bL[-1])
            Wm = np.linalg.cholesky(Tt["Sinv"]).T @ np.column_stack([Tt["J"][n] for n in NAMES])
            cos = float(Wm[:, 0] @ Wm[:, 1] / np.linalg.norm(Wm[:, 0]) / np.linalg.norm(Wm[:, 1]))
            r1, r0 = res[dkey][("meas+terr", 1.0, L)], res[dkey][("meas+terrφ", 1.0, L)]
            ok = lambda r: ("○" if r["par"]["c"]["ok"] else "×") + ("○" if r["par"]["φ"]["ok"] else "×")
            p(f"| {dkey} | {L:.4g} | {cos:+.2f} | {r1['joint0'][1]:.3f}・{r0['joint0'][1]:.3f} | {r1['joint0'][0]:.3f}・{r0['joint0'][0]:.3f} | "
              f"{r1['corr']:+.2f}・{r0['corr']:+.2f} | {ok(r1)}・{ok(r0)} |")
    p("")

    # ---- 6. 照らし合わせ（a）
    p("## 6. 照らし合わせ（a）：最後の区切り（16.25 m）の値とエピソードの終わりの値（地形だけ）\n")
    p("| 深さ | 観測 | 地形の信号 F_φφ | F_φφ の信号 ÷ sd | 地形の信号 F_cc | F_cc の信号 ÷ sd | 比 F_φφ（区切り ÷ 終わり） |")
    p("|---|---|---|---|---|---|---|")
    cmp_a = {}
    for dkey in [d for d in ("d6", "d9") if d in res]:
        eps = epss[dkey]
        ra = analyse([terrain_task(eps, binsets[dkey][-1])], a.boot)
        rb = analyse([terrain_task(eps, None, use_end=True)], a.boot)
        cmp_a[dkey] = ra["Fs"][0, 0] / rb["Fs"][0, 0]
        for lab, r in ((f"区切り {binsets[dkey][-1]}（{binsets[dkey][-1] * BIN:.3f}〜{(binsets[dkey][-1] + 1) * BIN:.3f} m）", ra), ("終わり（排土板を上げた後）", rb)):
            p(f"| {dkey} | {lab} | {r['Fs'][0, 0]:.1f} | {r['par']['φ']['ss']:.2f} | {r['Fs'][1, 1]:.1f} | {r['par']['c']['ss']:.2f} | "
              f"{cmp_a[dkey]:.2f} |")
    p("")
    p("点ごとの平均（区切り・終わり）：\n")
    for dkey in cmp_a:
        eps = epss[dkey]
        b = binsets[dkey][-1]
        for k in ("base", "phi_m10", "phi_p10"):
            mb = np.mean([[e[c].get(b) for c in TOBS] for e in eps[k]], axis=0)
            me = np.mean([e["end"] for e in eps[k]], axis=0)
            p(f"- {dkey} {k}：区切り " + ", ".join(f"{v:.3f}" for v in mb) + "／終わり " + ", ".join(f"{v:.3f}" for v in me))
    p("")

    # ---- 7. 照らし合わせ（b）
    if "d9" in res:
        p("## 7. 照らし合わせ（b）：d9 の L = 10 m と phase1 の flat_cut（10 m、終わりの値）の地形\n")
        X1, _, _ = p1_terrain_episodes([os.path.join(WS, "data/phase1/vis_net/run_*"), os.path.join(WS, "data/phase1/terrain_flat_cut/run_*")])
        p(f"phase1 の flat_cut：基準 {len(X1['base'])} 本、" + "、".join(f"{k} {len(X1[k])}" for k in POINTS if k in X1)
          + "。phase1 §8.7 の観測は pile_volume_vis（`_wide` でない）なので、`_wide` の場合も並べる。\n")
        # `_wide` の phase1 の終わりの値
        cit.OBS = ["vis_net_pos", "vis_net_neg", "pile_volume_vis_wide"]
        X1w, _, _ = p1_terrain_episodes([os.path.join(WS, "data/phase1/vis_net/run_*"), os.path.join(WS, "data/phase1/terrain_flat_cut/run_*")])
        cit.OBS = ["vis_net_pos", "vis_net_neg", "pile_volume_vis"]
        p("| 記録 | 観測 | 雑音の下限 | 信号 F_φφ | F_φφ の信号 ÷ sd | 信号 F_cc | F_cc の信号 ÷ sd |")
        p("|---|---|---|---|---|---|---|")
        b10 = [b for b in binsets["d9"] if (b + 1) * BIN <= 10.0 + 1e-9][-1]
        rows7 = {}
        for lab, mk in (("T60 d9 L = 10 m（区切り 15）", lambda fl: terrain_task(epss["d9"], b10, floor=fl)),
                        ("T60 d9 の終わり（16 m）", lambda fl: terrain_task(epss["d9"], None, use_end=True, floor=fl)),
                        ("phase1 flat_cut の終わり（pile_volume_vis）", lambda fl: terrain_task_X({k: X1[k] for k in POINTS}, floor=fl)),
                        ("phase1 flat_cut の終わり（_wide）", lambda fl: terrain_task_X({k: X1w[k] for k in POINTS}, floor=fl))):
            for fl in (True, False):
                r = analyse([mk(fl)], a.boot)
                sd = r["Fs"][0, 0] / r["par"]["φ"]["ss"]
                rows7[(lab, fl)] = (r["Fs"][0, 0], sd)
                p(f"| {lab} | | {'あり' if fl else 'なし'} | {r['Fs'][0, 0]:.1f} | {r['par']['φ']['ss']:.2f} | {r['Fs'][1, 1]:.1f} | {r['par']['c']['ss']:.2f} |")
        p("")
        for ref in ("phase1 flat_cut の終わり（pile_volume_vis）", "phase1 flat_cut の終わり（_wide）"):
            f1, s1 = rows7[("T60 d9 L = 10 m（区切り 15）", True)]
            f2, s2 = rows7[(ref, True)]
            p(f"- T60 d9 L = 10 m ÷ {ref}（雑音の下限あり）：F_φφ の比 {f1 / f2:.2f}、差 ÷ 標準誤差 {(f1 - f2) / math.hypot(s1, s2):+.2f}")
        p("")
        for k in ("base", "phi_m10", "phi_p10"):
            mb = np.mean([[e[c].get(b10) for c in TOBS] for e in epss["d9"][k]], axis=0)
            p(f"- 平均 {k}：T60 d9 区切り 15 " + ", ".join(f"{v:.3f}" for v in mb) + "／phase1 の終わり（_wide） " + ", ".join(f"{v:.3f}" for v in X1w[k].mean(axis=0)))
        p("")

    text = "\n".join(out)
    print(text)
    if a.report:
        os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    if a.fig and res:
        plot_fig(res, a.fig)


# ---------------------------------------------------------------- 図
COLORS = t60.COLORS


def plot_fig(res, path):
    """主の組（実機で測れる力＋地形、×1）の φ・c の下限（点推定と 16〜84%）を L に対して描く。
    細い破線は実機で測れる力だけ（点推定）。塗りの印は c・φ ともに ○、白抜きは ○ でない L"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "Noto Sans CJK JP", "font.size": 9,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#9c9c9c", "axes.labelcolor": "#333333",
                         "xtick.color": "#555555", "ytick.color": "#555555"})
    fig, axes = plt.subplots(1, 2, figsize=(8.0, 3.2), constrained_layout=True)
    for ax, i, lab, ylim in ((axes[0], 0, "φ の下限（範囲比）", (0, 0.6)), (axes[1], 1, "c の下限（範囲比）", (0, 0.04))):
        ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)
        ax.set_axisbelow(True)
        for dkey, rr in res.items():
            Ls = [L for L in rr["Ls"] if L < L_MAX]
            L = np.array(Ls)
            rows = [rr[("meas+terr", 1.0, x)] for x in Ls]
            pt = np.array([r["joint0"][i] for r in rows])
            lo = np.array([r["q"][0, i] for r in rows])
            hi = np.array([r["q"][2, i] for r in rows])
            ok = np.array([both_ok(r) for r in rows])
            ref = np.array([rr[("meas", 1.0, x)]["joint0"][i] for x in Ls])
            col = COLORS.get(dkey, "#666666")
            ax.fill_between(L, lo, np.minimum(hi, ylim[1]), color=col, alpha=0.15, linewidth=0)
            ax.plot(L, pt, color=col, linewidth=2, label=f"深さ {DEPTHS[dkey] * 100:g} cm")
            ax.plot(L, np.minimum(ref, ylim[1]), color=col, linewidth=1, linestyle=(0, (2, 2)))
            m = np.isfinite(pt)
            ax.scatter(L[m & ok], pt[m & ok], s=30, color=col, edgecolor=col, linewidth=1.5, zorder=3)
            ax.scatter(L[m & ~ok], pt[m & ~ok], s=30, facecolor="white", edgecolor=col, linewidth=1.5, zorder=3)
        if i == 0:
            ax.axhline(TARGET_PHI, color="#555555", linewidth=1, linestyle=(0, (4, 3)))
            ax.text(2.55, TARGET_PHI + 0.01, "目標 0.20", color="#555555", fontsize=8)
        ax.set_ylim(*ylim)
        ax.set_xlim(2.2, 9.6)
        ax.set_xlabel("削る距離 L [m]")
        ax.set_ylabel(lab)
    from matplotlib.lines import Line2D
    h, l = axes[0].get_legend_handles_labels()
    h.append(Line2D([], [], color="#777777", linewidth=1, linestyle=(0, (2, 2))))
    l.append("破線：実機で測れる力だけ")
    axes[0].legend(h, l, frameon=False, loc="lower left", fontsize=8)
    fig.savefig(path, dpi=200)


if __name__ == "__main__":
    main()
