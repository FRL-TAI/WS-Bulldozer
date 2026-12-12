"""
T58：刃の深さを変えた試し押し（ex_screen_d0/d2/d5_<点>）と T56 の s0（地面より 2 cm 上）で、深さ × 区切り × チャンネルの組ごとに
c と ρ の J を求め、§5 の3条件の判定・水増しを引いた対角での cos・c–ρ の相関（F そのまま）・範囲比の下限・正定値の標本の割合を出す。
あわせて、F_cc・F_ρρ の区切りごとの寄与、寄与のいちばん大きい区切りを除いたときの判定、区切り 0.3125 m との比較、κ > 2 の一覧を出す。

置き場所: analysis/screening/check_t58.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/screening/check_t58.py [--floor-scale 1] [--bin 0.625] [--nboot 1000] [--report 結果.md] [--json 結果.json]

水準：m2（T56 の s0、目標深さ −0.02 m ＝ 地面より 2 cm 上。data/screening/t56）、d0・d2・d5（目標深さ 0・0.02・0.05 m。data/screening/t58）。
行の選び方：走行中・前進の指令の行のうち、走り出し・目標深さ・速度の指令の変化から 1.5 秒を除き（check_screen と同じ）、さらに
  実際の刃先の深さが目標の ±1 cm に初めて入った時刻より前を除く（指令ではなく実際の深さで選ぶ。T58 の指示）。
区切り：距離の区切り（既定 0.625 m）。盛土の前（下端 < 3.0 m）・盛土の後（下端 ≥ 3.0 m）・すべての3つ。
  力（−F_x・−F_z）：m2 では盛土の後だけ（盛土の前は排土板が浮いていて力も雑音も 0）。d0・d2・d5 では盛土の前も使う。
  どの水準でも、基準の 15 本で標準偏差が 0 で下限もない成分（力が厳密に 0 の区切り）は除く。
  形の特徴量は盛土の後だけ（check_screen と同じ）。end（終わりの地形の3成分）は「すべて」の区切りだけに入れる。
  刃の前の体積は pile_volume_vis_wide・pile_volume_vis だけ（pile_volume は使わない）。
チャンネルの組：
  力だけ：Fx・Fz
  実機で測れる力：lift・tilt（シリンダの力）・drive（走行の駆動力）
  力以外のすべて：上の5つを除くすべて（ストローク・ピッチ・機体の高さ・対地速度・滑り・前方の高さ・刃の前の体積・形の特徴量・
    実際の刃先の深さ・end）。T56 の「力以外のすべて」と違い、シリンダの力・駆動力を含まない
  実機で測れるものすべて：実機で測れる力 ＋ 力以外のすべて（−F_x・−F_z を除く）
  すべて
Σ・J・判定：check_screen.build と check_channels_pile_push.analyse（T55・T56 と同じ）。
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
sys.path.insert(0, os.path.join(HERE, "..", "validation"))
sys.path.insert(0, HERE)
from check_physics import SETTLE, settled_cut_rows   # noqa: E402
from check_channels_pile_push import DESIGN, analyse  # noqa: E402
import check_screen as CS                              # noqa: E402

LEVELS = {   # 名前 → (データのフォルダ, エピソード名の案, 目標深さ)
    "m2": ("t56", "s0", -0.02),
    "d0": ("t58", "d0", 0.00),
    "d2": ("t58", "d2", 0.02),
    "d5": ("t58", "d5", 0.05),
    # 照らし合わせ用：phase1 の pile_push（目標深さ 0.02 m、同じ盛土・速度・距離。力の列だけ使える）
    "p1": ("phase1/pile_push", None, 0.02),
}
PREFIX = {"p1": "ex_ident_pile_push_"}
PILE_FRONT = 3.0
REACH = 0.01            # 実際の深さが目標からこの範囲に入った時刻から使う [m]
DEV_STOP = 0.04         # 止める条件：深さのずれの 95% 点
STALL = 0.2             # 止める条件：対地速度が指令のこの割合未満を失速とする
CS.CH["depth"] = (lambda r: r["depth"] * 1e3, 10.0, "mm", "実際の刃先の深さ。LiDAR の地表とストローク 約 1 cm【推】")
FORCE = ["Fx", "Fz"]
REAL_F = ["lift", "tilt", "drive"]
OTHER = ["liftpos", "tiltpos", "pitch", "zbody", "speed", "slip", "vis025", "vis050", "pvisw", "pvis",
         "peak", "slope", "spill", "depth", "end"]
GROUPS = [
    ("力だけ", FORCE),
    ("実機で測れる力", REAL_F),
    ("力以外のすべて", OTHER),
    ("実機で測れるものすべて", REAL_F + OTHER),
    ("すべて", FORCE + REAL_F + OTHER),
]
REGIONS = [
    ("盛土の前", lambda x0: x0 < PILE_FRONT),
    ("盛土の後", lambda x0: x0 >= PILE_FRONT),
    ("すべて", lambda x0: True),
]


def records(level):
    sub, plan, _ = LEVELS[level]
    if level in PREFIX:
        dirs, pre = sorted(glob.glob(os.path.join("data", sub, "run_*"))), PREFIX[level]
    else:
        dirs, pre = sorted(glob.glob(os.path.join("data/screening", sub, f"run_*_{sub}_{plan}_*"))), f"ex_screen_{plan}_"
    out = []
    for d in dirs:
        for line in open(os.path.join(d, "episodes.jsonl"), encoding="utf-8"):
            r = json.loads(line) if line.strip() else None
            if r and str(r.get("status")) == "ok" and r["episode_name"].startswith(pre):
                r["_dir"], r["_pt"] = d, r["episode_name"][len(pre):]
                if r["_pt"] in CS.POINTS:
                    out.append(r)
    return out


def rows_of(df):
    """解析に使う行（check_screen の除外 ＋ 実際の深さが目標に入る前を除く）と、実際の深さで除いた行の数"""
    run = df[df["phase"] == "running"].reset_index(drop=True)
    settled = settled_cut_rows(df, allow_nonpositive=True)
    t, v = run["t"].to_numpy(), run["cmd_vx"].to_numpy()
    last, lc = np.full(len(run), t[0]), t[0]
    for i in range(1, len(run)):
        if abs(v[i] - v[i - 1]) > 1e-6:
            lc = t[i]
        last[i] = lc
    ok_t = set(run["t"][(t - last >= SETTLE) & (v > 0.05)].round(6))
    fwd = settled[settled["t"].round(6).isin(ok_t)]
    inside = run[(run["depth"] - run["target_depth"]).abs() < REACH]
    t_reach = float(inside["t"].iloc[0]) if len(inside) else math.inf
    sel = fwd[fwd["t"] >= t_reach]
    return sel, len(fwd) - len(sel)


def load(level, bin_m):
    eps = {}
    info = {"n": 0, "dev_over": 0, "excluded": 0, "stall_rows": 0, "fwd_rows": 0, "reach_drop": 0, "x0": {}}
    use_force_before = LEVELS[level][2] >= 0
    for r in records(level):
        path = os.path.join(r["_dir"], r["file"])
        df = pd.read_csv(path)
        rows = settled_cut_rows(df, allow_nonpositive=True)
        dev95 = float(np.percentile(rows["depth"] - rows["target_depth"], 95))
        run = df[df["phase"] == "running"]
        fw = run[run["cmd_vx"] > 0.05]
        info["n"] += 1
        info["dev_over"] += dev95 > DEV_STOP
        info["stall_rows"] += int((fw["v_forward"] < STALL * fw["cmd_vx"]).sum())
        info["fwd_rows"] += len(fw)
        if dev95 > CS.MAX_DEV:
            info["excluded"] += 1
            continue
        sel, drop = rows_of(df)
        info["reach_drop"] += drop
        segs = []
        k = np.floor(sel["distance"] / bin_m).astype(int)
        for b, g in sel.groupby(k):
            if len(g) >= CS.MIN_ROWS_DIST * bin_m / CS.BIN:
                segs.append((f"d{b:02d}", g, "dist", b * bin_m))
        e = {c: {} for c in CS.CH}
        for name, g, kind, x0 in segs:
            info["x0"][name] = x0
            for c, (fn, *_r) in CS.CH.items():
                if fn is None:
                    continue
                if c in FORCE and x0 < PILE_FRONT and not use_force_before:
                    continue
                try:
                    e[c][name] = float(np.nanmean(fn(g)))
                except KeyError:   # 古い記録（p1）にない列
                    pass
        gp = os.path.splitext(path)[0] + "_heightgrid.csv"
        if os.path.exists(gp):
            # shape_values は距離の区切りの下端を CS.PILE_FRONT と比べる（x0 は m）
            for name, vals in CS.shape_values(gp, df, float(r["ground_h0"]), segs).items():
                for c, v in zip(CS.SHAPE, vals):
                    e[c][name] = float(v)
        e["end"] = np.array([run[kk].iloc[-1] if kk in run else np.nan for kk in CS.END])
        eps.setdefault(r["_pt"], []).append(e)
    # 基準で標準偏差 0、下限 0 の成分を除く（力が厳密に 0 の区切り）
    dropped = []
    for c, (fn, floor, *_r) in CS.CH.items():
        if floor > 0:
            continue
        for s in CS.common_segments(eps, c, lambda k: True):
            if np.std([e[c][s] for e in eps["base"]]) < 1e-9:
                dropped.append(f"{c}/{s}")
                for v in eps.values():
                    for e in v:
                        e[c].pop(s, None)
    info["dropped"] = dropped
    return eps, info


def keep_fn(info, region):
    f = dict(REGIONS)[region]
    return lambda s: s in info["x0"] and f(info["x0"][s])


def group_for(g, region):
    return g if region == "すべて" else [c for c in g if c != "end"]


def contributions(eps, g, keep, floor_scale):
    """F_cc・F_ρρ の区切りごとの寄与（J_k·(Σ⁻¹J)_k を区切りで足したもの ÷ F の対角。合計 1、負もありうる）"""
    X, S, ar, comp = CS.build(eps, g, keep, floor_scale)
    Sinv = np.linalg.inv(S)
    names = [s for c, s in comp] + ["end"] * (S.shape[0] - len(comp))
    out = {}
    for n in DESIGN:
        Jn = sum(w * X[k].mean(axis=0) for k, w in DESIGN[n].items())
        v = Jn * (Sinv @ Jn)
        tot = v.sum()
        agg = {}
        for s, x in zip(names, v):
            agg[s] = agg.get(s, 0.0) + x / tot
        out[n] = agg
    return out


def fmt_row(lv, region, gname, r, ar, share):
    cell = lambda nm: (f"{r['out'][nm]['p']:.2g} / {r['out'][nm]['infl_ratio']:.2f} / {r['out'][nm]['sig_sd']:.2f} / "
                       f"{'○' if r['out'][nm]['ok'] else '×'}")
    bc = r["boot_corr"]
    return (f"| {lv} | {region} | {gname} | {r['d']} | {cell('c')} | {cell('ρ')} | {r['cos_sig']:+.3f} | {r['corr']:+.3f} | "
            f"{bc[0]:+.2f} / {bc[2]:+.2f} | {r['pd_frac']:.0%} | {r['lb']['c']:.3f}・{r['lb']['ρ']:.3f} | "
            f"{max(r['kappa'].values()):.2f} | {ar:.2f} | {share['c'][0]:.0%} {share['c'][1]}・{share['ρ'][0]:.0%} {share['ρ'][1]} |")


HDR = ["| 水準 | 区切り | 組 | 成分 | c：p / 水増し÷F / 信号÷sd / 判定 | ρ：p / 水増し÷F / 信号÷sd / 判定 | cos（水増しを引いた対角） | 相関（F そのまま） | 相関 ブートストラップ 5/95% | 正定値 | 下限 c・ρ（2つ同時） | κ の最大 | AR | 1成分の寄与の最大 c・ρ |",
       "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]


def pack(r, ar, share):
    return dict(d=r["d"], cos=r["cos"], cos_sig=r["cos_sig"], corr=r["corr"], boot=[float(x) for x in r["boot_corr"]],
                pd=r["pd_frac"], lb=r["lb"], lb1=r["lb1"], kappa=r["kappa"], ar=ar, share=share,
                ok={k: bool(v["ok"]) for k, v in r["out"].items()}, p={k: v["p"] for k, v in r["out"].items()},
                infl={k: v["infl_ratio"] for k, v in r["out"].items()}, sig={k: float(v["sig_sd"]) for k, v in r["out"].items()})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", nargs="+", default=["m2", "d0", "d2", "d5"])
    ap.add_argument("--floor-scale", type=float, default=1.0)
    ap.add_argument("--bin", type=float, default=CS.BIN, help="距離の区切り [m]")
    ap.add_argument("--groups", nargs="+", help="組の名前で絞る（区切り 0.3125 m の比較で使う）")
    ap.add_argument("--nboot", type=int, default=1000)
    ap.add_argument("--no-detail", action="store_true", help="寄与・区切りを除いた判定を出さない")
    ap.add_argument("--report")
    ap.add_argument("--json")
    a = ap.parse_args()
    groups = [g for g in GROUPS if not a.groups or g[0] in a.groups]
    L = [f"# T58 刃の深さ × 区切り × チャンネルの組（区切り {a.bin:g} m、雑音の下限 ×{a.floor_scale:g}）", ""]
    J, kap, detail = {}, [], []
    L += ["## 記録", "", "| 水準 | 目標深さ | 記録 | 点ごと | 深さのずれの 95% 点 > 4 cm | 除いた（> 10 cm） | 失速の行 | 実際の深さで除いた行 | 下限 0 で除いた成分 |",
          "|---|---|---|---|---|---|---|---|---|"]
    data = {}
    for lv in a.levels:
        eps, info = load(lv, a.bin)
        data[lv] = (eps, info)
        n = "、".join(f"{k} {len(v)}" for k, v in sorted(eps.items()))
        L.append(f"| {lv} | {LEVELS[lv][2]:+.2f} m | {info['n']} | {n} | {info['dev_over']} | {info['excluded']} | "
                 f"{info['stall_rows']}/{info['fwd_rows']}（{info['stall_rows'] / max(info['fwd_rows'], 1):.1%}） | {info['reach_drop']} | "
                 f"{len(info['dropped'])}（{', '.join(info['dropped'][:6])}{' …' if len(info['dropped']) > 6 else ''}） |")
    L += ["", "## 判定・cos・相関・下限", ""] + HDR
    for lv in a.levels:
        eps, info = data[lv]
        for region, _f in REGIONS:
            keep = keep_fn(info, region)
            for gname, g0 in groups:
                g = group_for(g0, region)
                try:
                    X, S, ar, comp = CS.build(eps, g, keep, a.floor_scale)
                except Exception as ex:   # 成分がない
                    L.append(f"| {lv} | {region} | {gname} | 0 | — | — | | | | | | | | （{type(ex).__name__}） |")
                    continue
                if S.shape[0] == 0:
                    L.append(f"| {lv} | {region} | {gname} | 0 | — | — | | | | | | | | |")
                    continue
                r = analyse(X, S, a.nboot)
                share = CS.max_share(X, S, comp)
                L.append(fmt_row(lv, region, gname, r, ar, share))
                J[f"{lv}|{region}|{gname}"] = pack(r, ar, share)
                for pt, kv in r["kappa"].items():
                    if kv > 2:
                        kap.append(f"{lv}・{region}・{gname}・{pt}：κ {kv:.2f}")
    L += ["", "注：判定は p < 0.05、水増し ÷ F < 0.5、信号 ÷ ブートストラップの標準偏差 ≥ 2（§5）。cos は水増しを引いた対角、相関は F そのまま"
          "（2つのパラメータでは相関 = −cos（F そのまま））。下限は範囲比（c 30 kPa、ρ 700 kg/m³）。", ""]
    if not a.no_detail:
        L += ["## F_cc・F_ρρ の区切りごとの寄与（区切りは「すべて」。J_k·(Σ⁻¹J)_k を区切りで足して F の対角で割った値）", ""]
        for gname in ("力だけ", "実機で測れる力", "すべて"):
            g0 = dict(GROUPS)[gname]
            L += [f"### {gname}", "", "| 水準 | パラメータ | " + " | ".join(f"d{b:02d}" for b in range(23)) + " | end | 盛土の前の和 | 盛土の後の和 |",
                  "|---|---|" + "---|" * 26]
            for lv in a.levels:
                eps, info = data[lv]
                cb = contributions(eps, g0, keep_fn(info, "すべて"), a.floor_scale)
                for n in DESIGN:
                    agg = cb[n]
                    pre = sum(v for s, v in agg.items() if s != "end" and info["x0"][s] < PILE_FRONT)
                    post = sum(v for s, v in agg.items() if s != "end" and info["x0"][s] >= PILE_FRONT)
                    cells = [f"{agg[f'd{b:02d}']:+.2f}" if f"d{b:02d}" in agg else "" for b in range(23)]
                    L.append(f"| {lv} | {n} | " + " | ".join(cells) + f" | {agg.get('end', 0):+.2f} | {pre:+.2f} | {post:+.2f} |")
                    detail.append(dict(level=lv, group=gname, param=n, contrib=agg, pre=pre, post=post))
            L.append("")
        L += ["## 寄与のいちばん大きい区切りを除いたときの判定（区切りは「すべて」）", "", "| 水準 | 組 | 除いた区切り（ρ の寄与） | c：信号÷sd / 判定 | ρ：信号÷sd / 判定 | cos | 相関 |", "|---|---|---|---|---|---|---|"]
        for lv in a.levels:
            eps, info = data[lv]
            for gname in ("力だけ", "実機で測れる力", "すべて"):
                g0 = dict(GROUPS)[gname]
                k0 = keep_fn(info, "すべて")
                cb = contributions(eps, g0, k0, a.floor_scale)["ρ"]
                top = max((s for s in cb if s != "end"), key=lambda s: cb[s])
                keep = lambda s, top=top, k0=k0: k0(s) and s != top
                X, S, ar, comp = CS.build(eps, g0, keep, a.floor_scale)
                r = analyse(X, S, a.nboot)
                L.append(f"| {lv} | {gname} | {top}（{cb[top]:+.2f}） | {r['out']['c']['sig_sd']:.2f} / {'○' if r['out']['c']['ok'] else '×'} | "
                         f"{r['out']['ρ']['sig_sd']:.2f} / {'○' if r['out']['ρ']['ok'] else '×'} | {r['cos_sig']:+.3f} | {r['corr']:+.3f} |")
                J[f"{lv}|すべて（{top} を除く）|{gname}"] = pack(r, ar, CS.max_share(X, S, comp))
        L.append("")
    L += ["## κ > 2 の行", ""] + ([f"- {x}" for x in kap] or ["なし"])
    txt = "\n".join(L)
    print(txt)
    if a.report:
        open(a.report, "w", encoding="utf-8").write(txt + "\n")
    if a.json:
        json.dump(dict(rows=J, contrib=detail), open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)


if __name__ == "__main__":
    main()
