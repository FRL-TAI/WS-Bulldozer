"""
T59：phase1 の記録で、ρ を既知とした (c, φ) の同定可能性を出し直す（新しい収集はしない）。

置き場所: analysis/probe/check_t59.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/probe/check_t59.py [--boot 1000] [--report data/probe/t59/report_t59.md]

notes：decisions/2026-12-13_ρを既知としcとφを推定の対象にする.md、
       decisions/2026-12-13_推定の作業を地山の切削にし盛土が置かれる前に行う.md

記録・区切り・点は phase1 の check_ident_combine.TASKS と同じ（flat_cut 1〜15、flat_piecewise 1〜22 の 15 を除く、
pile_push 1〜22・深さのずれ 95% 点 10 cm 超を除く）。J は中心差分（check_ident.DESIGN）。
チャンネルの組：
  force：−F_x・−F_z。Σ は phase1 と同じ（check_pilot_phi.sigma_coeffs/sigma_model。雑音の下限なし）。
  meas ：実機で測れる力（リフト・チルトのシリンダの力＋走行の駆動力）。Σ は T55/T56/T58 と同じ作り方
         （基準の標準偏差に雑音の下限を足す。下限は drive 0.5・lift 0.3・tilt 0.3 kN、×0.5・1・2）。
F は (φ, c, ρ) で作り、(c, φ) は その部分行列（ρ・s は固定）。作業の組み合わせは F を足す。
判定（phase1 §5 の3条件）：χ² の p < 0.05（作業を足すときは χ² と自由度を足す）、水増し ÷ F < 0.5、
  信号（水増しを引いた F の対角）÷ ブートストラップの標準偏差 ≥ 2。
ブートストラップは check_ident_combine.boot_sig と同じ（seed 1、作業の順に毎回選び直す）。力だけの (φ, c, ρ) は
§8.4 の2つ目の表（check_ident_combine.py --params φ c ρ --boot-check）と同じ乱数の流れになる。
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
P1 = os.path.join(HERE, "..", "phase1")
sys.path.insert(0, P1)
sys.path.insert(0, os.path.join(HERE, "..", "validation"))
import check_ident_combine as cic          # noqa: E402
from check_ident import DESIGN, load_task   # noqa: E402
from check_ident_terrain import boot_terrain, fisher_terrain, terrain_task, OBS   # noqa: E402
import check_ident_terrain_combine as ctc   # noqa: E402
from check_physics import BIN, settled_cut_rows   # noqa: E402
from check_pilot_phi import sigma_coeffs, sigma_model   # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
NAMES = ["φ", "c", "ρ"]
WIDTH = {"φ": 25.0, "c": 30.0, "ρ": 700.0}
UNIT = {"φ": "°", "c": "kPa", "ρ": "kg/m³"}
RHO0 = 1474.0
R_SPROCKET = 0.352
MEAS = {   # 名前 → (列を作る関数, 雑音の下限 [kN])。T55/T56/T58 と同じ
    "drive": (lambda r: (r["right_track_effort"] + r["left_track_effort"]) / R_SPROCKET / 1e3, 0.5),
    "lift": (lambda r: r["lift_joint_effort"] / 1e3, 0.3),
    "tilt": (lambda r: r["tilt_joint_effort"] / 1e3, 0.3),
}
FORCE = {"Fx": lambda r: -r["F_total_x"] / 1e3, "Fz": lambda r: -r["F_total_z"] / 1e3}
POINTS = sorted({k for n in NAMES for k in DESIGN[n][1]} | {"base"})
TASK_ORDER = ["flat_cut", "flat_piecewise", "pile_push"]
COMBOS = [("flat_cut",), ("flat_piecewise",), ("flat_cut", "flat_piecewise"), ("pile_push",),
          ("flat_cut", "flat_piecewise", "pile_push")]
LAB = {"flat_cut": "flat_cut", "flat_piecewise": "flat_piecewise", "pile_push": "pile_push（参考）"}


def clab(c):
    return " ＋ ".join(c) if len(c) < 3 else "3つすべて（参考）"


# ---------------------------------------------------------------- 読み込み
def task_files(prefix, pattern):
    out = []
    for d in sorted(glob.glob(os.path.join(WS, pattern))):
        j = os.path.join(d, "episodes.jsonl")
        if not os.path.exists(j):
            continue
        for line in open(j, encoding="utf-8"):
            r = json.loads(line) if line.strip() else None
            if r and str(r.get("status")) == "ok" and r["episode_name"].startswith(prefix):
                pt = r["episode_name"][len(prefix):]
                if pt in POINTS:
                    out.append((pt, os.path.join(d, r["file"])))
    return out


def load_channels(t):
    """作業 t の点ごと・エピソードごとの、区切りの平均（Fx・Fz・drive・lift・tilt）と目標深さ"""
    prefix, (b0, b1), maxdev, pattern, skip = cic.TASKS[t]
    bins = [b for b in range(b0, b1 + 1) if b not in set(skip)]
    eps, tdep = {}, []
    for pt, path in task_files(prefix, pattern):
        rows = settled_cut_rows(pd.read_csv(path))
        if rows is None:
            continue
        if maxdev is not None and not float(np.percentile(np.abs(rows["depth"] - rows["target_depth"]), 95)) <= maxdev:
            continue
        k = np.floor(rows["distance"] / BIN).astype(int)
        e = {c: f(rows).groupby(k).mean().reindex(bins).to_numpy() for c, f in {**FORCE, **{m: v[0] for m, v in MEAS.items()}}.items()}
        eps.setdefault(pt, []).append(e)
        if pt == "base":
            tdep.append(rows["target_depth"].groupby(k).mean().reindex(bins).to_numpy())
    return bins, eps, np.nanmean(np.array(tdep), axis=0)


# ---------------------------------------------------------------- Σ と作業の dict（check_ident.load_task と同じ形）
def sigma_meas(Xb, chans, bins, scale):
    """T55 の build と同じ：基準の sd に下限を足し、チャンネル間は基準の相関（区切りで平均）、区切り間は AR(1)。
    AR は区切りの番号の差で数える（flat_piecewise の 15 を飛ばす）"""
    nb, m = len(bins), len(chans)
    pos = np.asarray(bins)
    res = Xb - Xb.mean(axis=0)
    sd = res.std(axis=0, ddof=1)
    floors = np.concatenate([np.full(nb, MEAS[c][1] * scale) for c in chans])
    lag1 = []
    for i in range(m):
        for a in range(nb):
            for b in np.nonzero(pos - pos[a] == 1)[0]:
                x, y = res[:, i * nb + a], res[:, i * nb + b]
                if x.std() > 0 and y.std() > 0:
                    lag1.append(np.corrcoef(x, y)[0, 1])
    ar = max(float(np.mean(lag1)) if lag1 else 0.0, 0.0)
    Rch = np.eye(m)
    for i in range(m):
        for j in range(i + 1, m):
            rr = [np.corrcoef(res[:, i * nb + b], res[:, j * nb + b])[0, 1] for b in range(nb)
                  if res[:, i * nb + b].std() > 0 and res[:, j * nb + b].std() > 0]
            Rch[i, j] = Rch[j, i] = float(np.mean(rr)) if rr else 0.0
    R = np.kron(Rch, ar ** np.abs(pos[:, None] - pos[None, :]))
    w, V = np.linalg.eigh(R)
    R = (V * np.clip(w, 1e-6, None)) @ V.T
    S = np.outer(sd, sd) * R + np.diag(floors ** 2)
    return S, ar


def make_task(X, S, bins, nch):
    Sinv = np.linalg.inv(S)
    d = S.shape[0]
    nrep = {k: len(v) for k, v in X.items()}
    mean = {k: v.mean(axis=0) for k, v in X.items()}
    kappa = {}
    for k, x in X.items():
        r = x - x.mean(axis=0)
        kappa[k] = float(np.mean([v @ Sinv @ v for v in r])) / (d * (len(x) - 1) / len(x))
    J = {n: sum(wt * mean[k] for k, wt in DESIGN[n][1].items()) for n in NAMES}
    infl = {n: d * sum(wt ** 2 * kappa[k] / nrep[k] for k, wt in DESIGN[n][1].items()) for n in NAMES}
    return dict(X=X, S=S, Sinv=Sinv, d=d, nrep=nrep, mean=mean, kappa=kappa, J=J, infl=infl, bins=list(bins), nch=nch)


def build_group(bins, eps, group, scale=1.0):
    chans = ["Fx", "Fz"] if group == "force" else list(MEAS)
    X = {k: np.array([np.concatenate([e[c] for c in chans]) for e in v]) for k, v in eps.items()}
    if any(np.isnan(x).any() for x in X.values()):
        raise SystemExit(f"{group}：区切りに欠けがある")
    nb = len(bins)
    if group == "force":
        co = sigma_coeffs(X["base"], nb, bins)
        S = sigma_model(co["sd"], nb, co["ar"], co["r_xz"], bins)
        ar = co["ar"]
    else:
        S, ar = sigma_meas(X["base"], chans, bins, scale)
    T = make_task(X, S, bins, len(chans))
    T["ar"] = ar
    return T


def subtask(T, cols):
    """成分 cols だけの作業（区切りの部分集合）。κ・水増しは部分で求め直す"""
    X = {k: v[:, cols] for k, v in T["X"].items()}
    return make_task(X, T["S"][np.ix_(cols, cols)], [], T["nch"])


# ---------------------------------------------------------------- 解析
def point(tasks, combo):
    F = sum(cic.fisher(tasks[t]) for t in combo)
    infl = np.array([sum(tasks[t]["infl"][n] for t in combo) for n in NAMES])
    chi = np.array([sum(cic.fisher(tasks[t])[i, i] / (tasks[t]["infl"][n] / tasks[t]["d"]) for t in combo) for i, n in enumerate(NAMES)])
    dof = sum(tasks[t]["d"] for t in combo)
    return F, infl, chi, dof


def bootstrap(tasks, combos, B, seed=1, extra=None):
    """check_ident_combine.boot_check と同じ乱数の流れ。各回、作業の順に boot_sig。組み合わせごとに水増しを引いた F の標本"""
    rng = np.random.default_rng(seed)
    samples = {c: [] for c in combos}
    for _ in range(B):
        per = {t: cic.boot_sig(tasks[t], rng) for t in tasks}
        for c in combos:
            samples[c].append(sum(per[t][0] for t in c) - np.diag(sum(per[t][1] for t in c)))
    return {c: np.array(v) for c, v in samples.items()}


def summarize(F, infl, chi, dof, samp, idx):
    """idx（NAMES の番号）の部分について、判定・cos・相関・下限・正定値の割合"""
    Fr = F[np.ix_(idx, idx)]
    Fs = Fr - np.diag(infl[idx])
    S_raw = samp[:, idx][:, :, idx]
    S = S_raw - (S_raw.mean(axis=0) - Fs)
    nP = len(idx)
    out = dict(names=[NAMES[i] for i in idx], par={})
    for a, i in enumerate(idx):
        sd = float(np.std(S[:, a, a], ddof=1))
        p = float(stats.chi2.sf(chi[i], dof))
        ratio = infl[i] / F[i, i]
        sig = Fs[a, a]
        out["par"][NAMES[i]] = dict(p=p, infl=ratio, sig=sig, sd=sd, ss=sig / sd,
                                    ok=(p < 0.05 and ratio < 0.5 and sig / sd >= 2),
                                    single=(1 / math.sqrt(sig)) if sig > 0 else math.nan)
    pd0 = np.linalg.eigvalsh(Fs).min() > 0
    pdmask = np.array([np.linalg.eigvalsh(x).min() > 0 for x in S])
    inv = [np.linalg.inv(x) for x in S[pdmask]]
    jb = np.array([np.sqrt(np.diag(M)) for M in inv]) if inv else np.empty((0, nP))
    Mi_raw = np.linalg.inv(Fr)
    pairs = [(a, b) for a in range(nP) for b in range(a + 1, nP)]
    out["pairs"] = {}
    for a, b in pairs:
        cos_sig = Fr[a, b] / math.sqrt(Fs[a, a] * Fs[b, b]) if Fs[a, a] > 0 and Fs[b, b] > 0 else math.nan
        cb = [M[a, b] / math.sqrt(M[a, a] * M[b, b]) for M in inv]
        out["pairs"][(out["names"][a], out["names"][b])] = dict(
            cos_raw=Fr[a, b] / math.sqrt(Fr[a, a] * Fr[b, b]), cos_sig=cos_sig,
            corr_raw=Mi_raw[a, b] / math.sqrt(Mi_raw[a, a] * Mi_raw[b, b]),
            corr_q=np.percentile(cb, [16, 50, 84]) if cb else np.full(3, math.nan))
    out.update(pd0=pd0, pdfrac=float(pdmask.mean()), evmin=float(np.linalg.eigvalsh(Fs).min()),
               joint0=np.sqrt(np.diag(np.linalg.inv(Fs))) if pd0 else np.full(nP, math.nan),
               joint_raw=np.sqrt(np.diag(Mi_raw)),
               q=np.percentile(jb, [16, 50, 84], axis=0) if len(jb) else np.full((3, nP), math.nan), Fs=Fs, S=S)
    return out


def bias_rho(F, infl, samp, drho):
    """ρ を Δρ（仮定 − 真）ずらしたときの (φ, c) の偏り −F_θθ⁻¹ F_θρ Δρ̃（範囲比）。F_θθ は水増しを引いた値"""
    th = [0, 1]
    Fs = F - np.diag(infl)
    A, b = Fs[np.ix_(th, th)], F[th, 2]
    S = samp - (samp.mean(axis=0) - Fs)
    res = {}
    for dr in drho:
        x = dr / WIDTH["ρ"]
        b0 = -np.linalg.solve(A, b) * x if np.linalg.eigvalsh(A).min() > 0 else np.full(2, math.nan)
        bs = np.array([-np.linalg.solve(M[np.ix_(th, th)], M[th, 2]) * x for M in S if np.linalg.eigvalsh(M[np.ix_(th, th)]).min() > 0])
        c_only = -F[1, 2] / Fs[1, 1] * x if Fs[1, 1] > 0 else math.nan
        cs = np.array([-M[1, 2] / M[1, 1] * x for M in S if M[1, 1] > 0])
        res[dr] = dict(joint=b0, q=np.percentile(bs, [16, 84], axis=0) if len(bs) else np.full((2, 2), math.nan),
                       c_only=c_only, cq=np.percentile(cs, [16, 84]) if len(cs) else (math.nan, math.nan))
    return res


def fmt_p(p):
    return f"{p:.1g}" if p > 0 else "< 1e-300"


def judge_cell(r, n):
    q = r["par"][n]
    return f"{fmt_p(q['p'])} / {q['infl']:.2f} / {q['ss']:.2f} / {'○' if q['ok'] else '×'}"


def joint_cell(r, i):
    j0 = f"{r['joint0'][i]:.3f}" if r["pd0"] else "正定値でない"
    q = r["q"][:, i]
    return f"{j0}（{q[1]:.3f}；{q[0]:.3f}〜{q[2]:.3f}）"


# ---------------------------------------------------------------- 本体
def main():
    ap = argparse.ArgumentParser(description="T59：ρ を既知とした (c, φ) の同定可能性（phase1 の記録）")
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--report")
    a = ap.parse_args()
    cic.NAMES = list(NAMES)
    out = []
    p = out.append
    p("# T59 phase1 の記録で、ρ を既知とした (c, φ) の同定可能性\n")

    # 読み込み
    raw, tdep = {}, {}
    for t in TASK_ORDER:
        bins, eps, td = load_channels(t)
        raw[t] = (bins, eps)
        tdep[t] = td
    # phase1 の load_task と力の観測が一致するか（照らし合わせ）
    p("## 0. 記録と照らし合わせ\n")
    p("| 作業 | 区切り | 点ごとの本数 | phase1 の load_task との差（力の観測の最大の絶対差 [kN]） |")
    p("|---|---|---|---|")
    groups = {"force": {}, "meas": {}}
    for t in TASK_ORDER:
        bins, eps = raw[t]
        prefix, (b0, b1), maxdev, pattern, skip = cic.TASKS[t]
        L = load_task([os.path.join(WS, pattern)], prefix, range(b0, b1 + 1), maxdev, skip, NAMES)
        groups["force"][t] = build_group(bins, eps, "force")
        groups["meas"][t] = build_group(bins, eps, "meas")
        diff = max(float(np.abs(np.sort(L["X"][k], axis=0) - np.sort(groups["force"][t]["X"][k], axis=0)).max()) for k in POINTS)
        same_infl = max(abs(L["infl"][n] - groups["force"][t]["infl"][n]) for n in NAMES)
        p(f"| {t} | {bins[0]}〜{bins[-1]}（{len(bins)}） | " + "、".join(f"{k} {len(eps[k])}" for k in POINTS)
          + f" | {diff:.2e}（水増しの差 {same_infl:.1e}） |")
    p("")

    # ---- 1. 判定・cos・相関・下限
    p("## 1. (c, φ) の2つ同時（ρ・s は固定）と、参考の (φ, c, ρ) の3つ同時\n")
    p("判定のセルは「χ² の p / 水増し ÷ F / 信号 ÷ ブートストラップの標準偏差 / 判定」。作業を足す行の p は χ² と自由度を足して求めた。"
      "下限は範囲比（φ 25°、c 30 kPa、ρ 700 kg/m³）で、「水増しを引いた F の点推定（正定値の標本の中央値；16〜84%）」。"
      f"ブートストラップ {a.boot} 回（偏りを引いた標本）。cos は水増しを引いた対角での cos（F_ij ÷ √(信号_i 信号_j)。雑音で |cos| > 1 になりうる）、"
      "相関は F そのままの逆行列から（2つのパラメータでは相関 = −cos（F そのまま））。\n")
    res = {}
    for g, glab in (("force", "力だけ（−F_x・−F_z）"), ("meas", "実機で測れる力（リフト・チルト・駆動力、雑音の下限 ×1）")):
        tasks = groups[g]
        samp = bootstrap(tasks, COMBOS, a.boot)
        res[g] = {}
        p(f"### 1.{1 if g == 'force' else 2} {glab}\n")
        p("| 作業 | 成分 | c | φ | cos（水増しを引いた対角） | cos（F そのまま） | c–φ の相関（F そのまま） | 相関（正定値の標本 16/50/84%） | 正定値の標本 | 下限 c（2つ同時） | 下限 φ（2つ同時） | 下限 c・φ（1つだけ） |")
        p("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for c in COMBOS:
            F, infl, chi, dof = point(tasks, c)
            r2 = summarize(F, infl, chi, dof, samp[c], [1, 0])   # (c, φ)
            r3 = summarize(F, infl, chi, dof, samp[c], [0, 1, 2])
            res[g][c] = dict(F=F, infl=infl, samp=samp[c], r2=r2, r3=r3)
            pc = r2["pairs"][("c", "φ")]
            cq = pc["corr_q"]
            p(f"| {clab(c)} | {dof} | {judge_cell(r2, 'c')} | {judge_cell(r2, 'φ')} | {pc['cos_sig']:+.3f} | {pc['cos_raw']:+.3f} | {pc['corr_raw']:+.3f} | "
              f"{cq[0]:+.2f} / {cq[1]:+.2f} / {cq[2]:+.2f} | {r2['pdfrac']:.0%} | {joint_cell(r2, 0)} | {joint_cell(r2, 1)} | "
              f"{r2['par']['c']['single']:.3f}・{r2['par']['φ']['single']:.3f} |")
        p("\n**参考：(φ, c, ρ) の3つ同時**（§8.4 の2つ目の表と照らし合わせる）\n")
        p("| 作業 | 判定 φ | 判定 c | 判定 ρ | 信号 ÷ 標準偏差（φ・c・ρ） | 下限 φ | 下限 c | 下限 ρ | 正定値の標本 | cos 水増しを引いた対角（c–φ・c–ρ・φ–ρ） | 相関 F そのまま（c–φ・c–ρ・φ–ρ） |")
        p("|---|---|---|---|---|---|---|---|---|---|---|")
        for c in COMBOS:
            r3 = res[g][c]["r3"]
            pr = r3["pairs"]
            keys = [("φ", "c"), ("c", "ρ"), ("φ", "ρ")]
            p(f"| {clab(c)} | {judge_cell(r3, 'φ')} | {judge_cell(r3, 'c')} | {judge_cell(r3, 'ρ')} | "
              + "・".join(f"{r3['par'][n]['ss']:.2f}" for n in NAMES) + " | "
              + " | ".join(joint_cell(r3, i) for i in range(3)) + f" | {r3['pdfrac']:.0%} | "
              + "・".join(f"{pr[k]['cos_sig']:+.2f}" for k in keys) + " | " + "・".join(f"{pr[k]['corr_raw']:+.2f}" for k in keys) + " |")
        p("")

    # 雑音の下限の倍率（実機で測れる力）
    p("### 1.3 実機で測れる力：雑音の下限を 0.5・2 倍にした場合（(c, φ) の2つ同時）\n")
    p("| 下限の倍率 | 作業 | c | φ | cos（水増しを引いた対角） | c–φ の相関 | 正定値の標本 | 下限 c・φ（2つ同時） |")
    p("|---|---|---|---|---|---|---|---|")
    for sc in (0.5, 2.0):
        tasks = {t: build_group(*raw[t], "meas", sc) for t in TASK_ORDER}
        samp = bootstrap(tasks, COMBOS, a.boot)
        for c in COMBOS[:3]:
            F, infl, chi, dof = point(tasks, c)
            r2 = summarize(F, infl, chi, dof, samp[c], [1, 0])
            pc = r2["pairs"][("c", "φ")]
            p(f"| ×{sc:g} | {clab(c)} | {judge_cell(r2, 'c')} | {judge_cell(r2, 'φ')} | {pc['cos_sig']:+.3f} | {pc['corr_raw']:+.3f} | {r2['pdfrac']:.0%} | "
              f"{joint_cell(r2, 0)}・{joint_cell(r2, 1)} |")
    p("")

    # ---- 2. ρ のずれによる偏り
    p("## 2. ρ のずれによる (c, φ) の偏り\n")
    p("Δρ は「仮定した ρ − 真の ρ」。偏り = −F_θθ⁻¹ F_θρ Δρ̃（θ = (φ, c)、範囲比。F_θθ は水増しを引いた値、F_θρ は水増しされない）。"
      "括弧内は偏りを引いたブートストラップの標本（F_θθ が正定値のもの）の 16〜84%。"
      "「c だけ」は φ も既知としたときの c の偏り（−F_cρ / F_cc · Δρ̃）。範囲の端は、真の ρ が 1,200・1,900 で 1,474 と仮定した場合"
      "（Δρ = +274・−426。±70 の差分を線形に延ばした値）。\n")
    drs = [100.0, -100.0, RHO0 - 1200.0, RHO0 - 1900.0]
    p("| 組 | 作業 | Δρ [kg/m³] | c の偏り [kPa]（範囲比） | φ の偏り [°]（範囲比） | c だけ [kPa] | k = −(c だけの偏り)/Δρ [kPa/(kg/m³)] |")
    p("|---|---|---|---|---|---|---|")
    for g, glab in (("force", "力だけ"), ("meas", "実機で測れる力")):
        for c in COMBOS[:3] + [COMBOS[3]]:
            R = res[g][c]
            bb = bias_rho(R["F"], R["infl"], R["samp"], drs)
            for dr in drs:
                b = bb[dr]
                bc, bphi = b["joint"][1], b["joint"][0]
                qc, qp = b["q"][:, 1], b["q"][:, 0]
                p(f"| {glab} | {clab(c)} | {dr:+.0f} | {bc * 30:+.2f}（{bc:+.3f}；{qc[0] * 30:+.2f}〜{qc[1] * 30:+.2f}） | "
                  f"{bphi * 25:+.2f}（{bphi:+.3f}；{qp[0] * 25:+.2f}〜{qp[1] * 25:+.2f}） | {b['c_only'] * 30:+.2f}（{b['cq'][0] * 30:+.2f}〜{b['cq'][1] * 30:+.2f}） | "
                  f"{-b['c_only'] * 30 / dr:.4f} |")
    p("")
    p("**範囲全体での効きの大きさ**（√(信号) は、範囲の幅だけ動かしたときの観測の変化を Σ で測った長さ）\n")
    p("| 組 | 作業 | √信号 φ | √信号 c | √信号 ρ | ρ ÷ c |")
    p("|---|---|---|---|---|---|")
    for g, glab in (("force", "力だけ"), ("meas", "実機で測れる力")):
        for c in COMBOS[:4]:
            R = res[g][c]
            s = np.diag(R["F"]) - R["infl"]
            rt = [math.sqrt(x) if x > 0 else math.nan for x in s]
            p(f"| {glab} | {clab(c)} | {rt[0]:.2f} | {rt[1]:.2f} | {rt[2]:.2f} | {rt[2] / rt[1]:.2f} |")
    p("")

    # ---- 3. 区切りごとの寄与
    p("## 3. 区切りごとの寄与（力だけ・実機で測れる力）\n")
    p("寄与：F_ij を成分ごとの J_i,k (Σ⁻¹J_j)_k（対称化）に分け、同じ区切りの成分（チャンネル）を足した。合計は F。"
      "対角は水増しを引いた値（水増しは成分に均等に割り当てる。κ は点ごと1つなので）。負の値もありうる。"
      "区間だけの解析は、その区切りの成分だけ（Σ の部分行列、κ・水増しは求め直し）で (c, φ) を判定した値（区間の外の情報を使わない場合）。\n")
    sub = 0
    for g, glab in (("force", "力だけ"), ("meas", "実機で測れる力")):
        for t in ("flat_cut", "flat_piecewise"):
            sub += 1
            T = groups[g][t]
            bins = T["bins"]
            nb, nch, d = len(bins), T["nch"], T["d"]
            Jm = np.column_stack([T["J"][n] for n in NAMES])
            SJ = T["Sinv"] @ Jm
            C = np.einsum("ki,kj->kij", Jm, SJ)
            C = (C + C.transpose(0, 2, 1)) / 2
            per_bin = np.array([sum(C[ch * nb + b] for ch in range(nch)) for b in range(nb)])
            infl = np.array([T["infl"][n] for n in NAMES])
            p(f"### 3.{sub} {glab}：{t}\n")
            p("| 区切り | 距離 [m] | 目標深さ [cm] | F_cc（信号） | F_φφ（信号） | F_cφ | F_cρ | 寄与の割合 c・φ |")
            p("|---|---|---|---|---|---|---|---|")
            Fd = np.diag(Jm.T @ SJ) - infl
            for b in range(nb):
                M = per_bin[b]
                sc = M[1, 1] - infl[1] * nch / d
                sp = M[0, 0] - infl[0] * nch / d
                p(f"| {bins[b]} | {bins[b] * BIN:.3f}〜{(bins[b] + 1) * BIN:.3f} | {tdep[t][b] * 100:.1f} | {sc:.1f} | {sp:.1f} | {M[0, 1]:+.1f} | {M[1, 2]:+.1f} | "
                  f"{sc / Fd[1]:.0%}・{sp / Fd[0]:.0%} |")
            # 区間
            if t == "flat_piecewise":
                lev = np.array([min((12, 6, 9), key=lambda z: abs(z - x * 100)) for x in tdep[t]])
                secs = [(f"深さ {z} cm（区切り {', '.join(str(bins[b]) for b in np.nonzero(lev == z)[0])}）", list(np.nonzero(lev == z)[0])) for z in (12, 6, 9)]
                secs += [("12 cm ＋ 6 cm", list(np.nonzero(lev != 9)[0])), ("6 cm ＋ 9 cm", list(np.nonzero(lev != 12)[0])),
                         ("12 cm ＋ 9 cm", list(np.nonzero(lev != 6)[0]))]
            else:
                thirds = np.array_split(np.arange(nb), 3)
                secs = [(f"区切り {bins[s[0]]}〜{bins[s[-1]]}", list(s)) for s in thirds]
            secs.append(("すべて", list(range(nb))))
            p("\n| 区間 | 成分 | 区間の寄与の合計 F_cc・F_φφ（信号）・F_cφ | 区間だけ：c | 区間だけ：φ | cos（水増しを引いた対角） | c–φ の相関 | 正定値の標本 | 下限 c・φ（2つ同時） |")
            p("|---|---|---|---|---|---|---|---|---|")
            for lab, bs in secs:
                M = sum(per_bin[b] for b in bs)
                sc = M[1, 1] - infl[1] * nch * len(bs) / d
                sp = M[0, 0] - infl[0] * nch * len(bs) / d
                cols = [ch * nb + b for ch in range(nch) for b in bs]
                Ts = subtask(T, cols)
                smp = bootstrap({t: Ts}, [(t,)], a.boot)[(t,)]
                F, inf_, chi, dof = point({t: Ts}, (t,))
                r2 = summarize(F, inf_, chi, dof, smp, [1, 0])
                pc = r2["pairs"][("c", "φ")]
                p(f"| {lab} | {dof} | {sc:.1f}・{sp:.1f}・{M[0, 1]:+.1f} | {judge_cell(r2, 'c')} | {judge_cell(r2, 'φ')} | {pc['cos_sig']:+.3f} | {pc['corr_raw']:+.3f} | "
                  f"{r2['pdfrac']:.0%} | {joint_cell(r2, 0)}・{joint_cell(r2, 1)} |")
            p("")

    # ---- 4. 地形の経路の φ との組み合わせ
    p("## 4. 参考：地形の経路の φ を足した (c, φ)\n")
    p("地形の経路（§8.7、エピソードの終わりの3成分）の φ の F（水増しを引いた値）を、力の (c, φ) の F に共通の φ で足した。"
      "地形の c は判定しない（§8.7）ので入れない。s・締固めは固定。ブートストラップは力・地形を同じ回で選び直す。\n")
    TT = {}
    for t in ("flat_cut", "flat_piecewise"):
        prefix, pats, names, maxdev = ctc.TTASKS[t]
        X, _, _, _ = ctc.load(prefix, pats, maxdev)
        nb = len(X["base"])
        dd = len(OBS)
        TT[t] = terrain_task(X, ["φ"], (nb - dd - 2) / (nb - 1))
    p("| 組 | 作業 | 地形の φ：信号 ÷ 標準偏差 | c | φ | cos（水増しを引いた対角） | c–φ の相関（水増しを引いた F） | 正定値の標本 | 下限 c（2つ同時） | 下限 φ（2つ同時） | 力だけの下限 c・φ（2つ同時） |")
    p("|---|---|---|---|---|---|---|---|---|---|---|")
    for g, glab in (("force", "力だけ ＋ 地形"), ("meas", "実機で測れる力 ＋ 地形")):
        tasks = groups[g]
        combos = [("flat_cut",), ("flat_piecewise",), ("flat_cut", "flat_piecewise")]
        rng = np.random.default_rng(2)
        sm = {c: [] for c in combos}
        tsm = {c: [] for c in combos}
        for _ in range(a.boot):
            fb = {t: (lambda r: r[0] - np.diag(r[1]))(cic.boot_sig(tasks[t], rng)) for t in ("flat_cut", "flat_piecewise")}
            tb = {t: float((lambda r: r[0][0, 0] - r[1][0])(boot_terrain(TT[t], ["φ"], rng))) for t in TT}
            for c in combos:
                M = sum(fb[t] for t in c)[np.ix_([1, 0], [1, 0])].copy()
                M[1, 1] += sum(tb[t] for t in c)
                sm[c].append(M)
                tsm[c].append(sum(tb[t] for t in c))
        for c in combos:
            F, infl, chi, dof = point(tasks, c)
            Fs = (F - np.diag(infl))[np.ix_([1, 0], [1, 0])]
            tF = sum(float(fisher_terrain(TT[t], ["φ"])[0, 0] - TT[t]["infl"]["φ"]) for t in c)
            F0 = Fs.copy()
            F0[1, 1] += tF
            S_raw = np.array(sm[c])
            S = S_raw - (S_raw.mean(axis=0) - F0)
            tss = np.array(tsm[c])
            tss = tss - (tss.mean() - tF)
            pd0 = np.linalg.eigvalsh(F0).min() > 0
            pdm = np.array([np.linalg.eigvalsh(x).min() > 0 for x in S])
            jb = np.array([np.sqrt(np.diag(np.linalg.inv(x))) for x in S[pdm]])
            q = np.percentile(jb, [16, 50, 84], axis=0)
            M0 = np.linalg.inv(F0) if pd0 else None
            j0 = np.sqrt(np.diag(M0)) if pd0 else [math.nan] * 2
            sd = [float(np.std(S[:, i, i], ddof=1)) for i in range(2)]
            r2f = res[g][c]["r2"]
            cs = F0[0, 1] / math.sqrt(F0[0, 0] * F0[1, 1]) if F0[0, 0] > 0 and F0[1, 1] > 0 else math.nan
            corr = M0[0, 1] / math.sqrt(M0[0, 0] * M0[1, 1]) if pd0 else math.nan
            p(f"| {glab} | {clab(c)} | {tF / np.std(tss, ddof=1):.2f} | 信号 ÷ sd {F0[0, 0] / sd[0]:.2f} | 信号 ÷ sd {F0[1, 1] / sd[1]:.2f} | {cs:+.3f} | {corr:+.3f} | {pdm.mean():.0%} | "
              f"{j0[0]:.3f}（{q[1, 0]:.3f}；{q[0, 0]:.3f}〜{q[2, 0]:.3f}） | {j0[1]:.3f}（{q[1, 1]:.3f}；{q[0, 1]:.3f}〜{q[2, 1]:.3f}） | "
              f"{joint_cell(r2f, 0)}・{joint_cell(r2f, 1)} |")
    p("")

    # ---- κ と Σ の係数
    p("## 5. 補足：作業ごとの κ（J に使う点）と Σ の係数\n")
    p("| 組 | 作業 | 成分 | AR(1) | κ（" + "・".join(POINTS) + "） |")
    p("|---|---|---|---|---|")
    for g in ("force", "meas"):
        for t in TASK_ORDER:
            T = groups[g][t]
            p(f"| {g} | {t} | {T['d']} | {T['ar']:.2f} | " + "・".join(f"{T['kappa'][k]:.2f}" for k in POINTS) + " |")
    text = "\n".join(out)
    print(text)
    if a.report:
        os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
