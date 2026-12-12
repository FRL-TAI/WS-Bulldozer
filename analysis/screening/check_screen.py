"""
T56：ふるい分けの実験（ex_screen_<案>_<点>）の記録から、案ごと・チャンネルの組ごとに c と ρ の J を求め、
§5 の3条件の判定・範囲比の下限・白色化した cos(J_c, J_ρ)・c–ρ の相関を出す。

置き場所: analysis/screening/check_screen.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/screening/check_screen.py --plans s0 s1 s2 [--floor-scale 0.5] [--report 結果.md] [--nboot 1000]

区間（成分の単位）：
  距離の区切り：0.625 m（check_physics.BIN）。走行中で前進の指令の行のうち、走り出し・目標深さの変化・速度の指令の変化から
    1.5 秒を除いた行（settled_cut_rows(allow_nonpositive=True) ＋ 速度の指令の変化の除外）。区切り k は [k·BIN, (k+1)·BIN)。
  S2 の時間の区切り：0.5 秒。停止（stop1：速度の指令 0、後退の前）・後退（back：指令 < 0）・最後の停止（stop2：後退の後の指令 0）。
    それぞれの区間に入った時刻からの経過で区切る（除外なし）。
  成分は、その案の「すべてのエピソードに値がある」区間だけを使う。
  区間ごとのチャンネル：
    力（Fx・Fz）は、距離の区切りと stop1 だけ（後退・最後の停止は排土板が離れていて力がほぼ 0。関門3）。
    距離の区切りの力は、下端 ≥ 3.0 m（盛土に当たった後）だけ（当たる前は排土板が浮いていて力も雑音も 0 で、Σ が特異になる）。
    形の特徴量は、刃先が盛土の前端（x = 3.0 m）に届いた後の区間だけ（距離の区切りは下端 ≥ 3.0 m、時間の区切りはすべて）。
    ほかのチャンネルはすべての区間。
  値：区間に入る blade_state の全行の平均。形の特徴量は、区間の時刻の範囲に入る格子の全時点の平均
    （格子の時刻は、エピソードの CSV と格子の最初の記録（lowering の始まり）で合わせる）。
  end：エピソードの終わりの地形の3成分（vis_net_pos・vis_net_neg・pile_volume_vis。running の最後の行）。
Σ・J・判定：check_channels_pile_push.py（T55）と同じ（基準の繰り返しの sd に雑音の下限を足し、チャンネル間は基準の相関、
  区間の間は AR(1)。J は中心差分で範囲比。判定は p < 0.05、水増し ÷ F < 0.5、信号 ÷ ブートストラップの標準偏差 ≥ 2）。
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
from check_physics import BIN, SETTLE, settled_cut_rows   # noqa: E402
from check_channels_pile_push import DESIGN, analyse      # noqa: E402
import heightgrid as HG                                   # noqa: E402

DATA = "data/screening/t56"
POINTS = ("base", "c_m1p5", "c_p1p5", "rho_m70", "rho_p70")
MAX_DEV = 0.10          # 解析から除く深さのずれの 95% 点（phase1 と同じ）
DEV_STOP = 0.04         # 止める条件の判定（元の地面より 2 cm 下 ＝ 目標より 4 cm 下）
TBIN = 0.5              # S2 の時間の区切り [s]
MIN_ROWS_DIST = 10      # 区切りに要る行の数（50 Hz。端の欠けた区切りを除く）
NEAREST = 0.3          # 時間の区切りに格子の時点がないとき、使ってよい最も近い時点までの時間 [s]
MIN_ROWS_TIME = 20      # 時間の区切り（0.5 秒 ＝ 25 行）に要る行の数
PILE_FRONT = 3.0
R_SPROCKET = 0.352
FORCE = ("Fx", "Fz")
SHAPE = ("peak", "slope", "spill")

# チャンネル：名前 → (行から値を作る関数, 雑音の下限, 単位, 根拠)。T55 の表の値。形の特徴量は格子から（下の shape_bins）
CH = {
    "Fx":      (lambda r: -r["F_total_x"] / 1e3, 0.0, "kN", "力（phase1 と同じ。下限なし）"),
    "Fz":      (lambda r: -r["F_total_z"] / 1e3, 0.0, "kN", "力（phase1 と同じ。下限なし）"),
    "drive":   (lambda r: (r["right_track_effort"] + r["left_track_effort"]) / R_SPROCKET / 1e3, 0.5, "kN", "走行の駆動力：差圧計 0.5%FS 相当"),
    "lift":    (lambda r: r["lift_joint_effort"] / 1e3, 0.3, "kN", "リフトのシリンダの力：圧力計 0.5%FS 相当"),
    "tilt":    (lambda r: r["tilt_joint_effort"] / 1e3, 0.3, "kN", "チルトのシリンダの力：同上"),
    "liftpos": (lambda r: r["lift_joint_pos"] * 1e3, 0.5, "mm（関節の値×1e3）", "ストロークセンサの分解能 約 0.5 mm"),
    "tiltpos": (lambda r: r["tilt_joint_pos"] * 1e3, 0.5, "mm（関節の値×1e3）", "同上"),
    "pitch":   (lambda r: np.degrees(r["pitch"]), 0.02, "deg", "IMU の傾斜（区切りの平均）0.02°"),
    "zbody":   (lambda r: r["z"] * 1e3, 10.0, "mm", "RTK-GNSS の高さ 約 1 cm"),
    "speed":   (lambda r: r["v_forward"] * 1e3, 5.0, "mm/s", "対地速度 5 mm/s"),
    "slip":    (lambda r: r["slip_ratio"], 0.01, "-", "滑り：速度の下限 5 mm/s ÷ 0.5 m/s【推】"),
    "vis025":  (lambda r: r["ground_vis_025cm"] * 1e3, 10.0, "mm", "刃先の前 25 cm の粒子を含む高さ。LiDAR 約 1 cm"),
    "vis050":  (lambda r: r["ground_vis_050cm"] * 1e3, 10.0, "mm", "刃先の前 50 cm の粒子を含む高さ。LiDAR 約 1 cm"),
    "pvisw":   (lambda r: r["pile_volume_vis_wide"] * 1e3, 5.0, "L", "pile_volume_vis_wide。pile_volume_vis と同じ 5 L（決定）"),
    "pvis":    (lambda r: r["pile_volume_vis"] * 1e3, 5.0, "L", "LiDAR 1 cm × 面積 約 0.5 m² → 5 L"),
    "peak":    (None, 10.0, "mm", "刃の前の最大の高さ。LiDAR 約 1 cm"),
    "slope":   (None, 0.01, "-", "前面の傾き。高さ 1 cm ÷ 水平 1 m【推】"),
    "spill":   (None, 10.0, "L", "横にこぼれた土。1 cm × 1 m²【推】"),
}
END = {"vis_net_pos": 0.01, "vis_net_neg": 0.01, "pile_volume_vis": 0.005}   # m³（T55 と同じ）
NONFORCE = ["drive", "lift", "tilt", "liftpos", "tiltpos", "pitch", "zbody", "speed", "slip", "vis025", "vis050",
            "pvisw", "pvis", *SHAPE, "end"]
GROUPS = [
    ("力だけ", list(FORCE)),
    ("ピッチだけ", ["pitch"]),
    ("pile_volume_vis_wide だけ", ["pvisw"]),
    ("pile_volume_vis だけ", ["pvis"]),
    ("形の特徴量だけ", list(SHAPE)),
    ("力以外のすべて", NONFORCE),
    ("すべて", list(FORCE) + NONFORCE),
]


def run_dirs(plan):
    return sorted(glob.glob(os.path.join(DATA, f"run_*_t56_{plan}_*")))


def records(plan):
    out = []
    for d in run_dirs(plan):
        for line in open(os.path.join(d, "episodes.jsonl"), encoding="utf-8"):
            r = json.loads(line) if line.strip() else None
            if r and str(r.get("status")) == "ok":
                pt = r["episode_name"][len(f"ex_screen_{plan}_"):]
                r["_dir"], r["_pt"] = d, pt
                out.append(r)
    return out


def segments(df, plan):
    """区間の一覧：[(区間の名前, 行の DataFrame, 種類 'dist' / 'stop1' / 'back' / 'stop2')]"""
    run = df[df["phase"] == "running"].reset_index(drop=True)
    settled = settled_cut_rows(df, allow_nonpositive=True)
    if settled is None:
        return []
    # 速度の指令の変化から SETTLE 秒を除く（S1 の速度の切り替え）
    t, v = run["t"].to_numpy(), run["cmd_vx"].to_numpy()
    last = np.full(len(run), t[0])
    lc = t[0]
    for i in range(1, len(run)):
        if abs(v[i] - v[i - 1]) > 1e-6:
            lc = t[i]
        last[i] = lc
    ok_t = set(run["t"][(t - last >= SETTLE) & (v > 0.05)].round(6))
    fwd = settled[settled["t"].round(6).isin(ok_t)]
    segs = []
    k = np.floor(fwd["distance"] / BIN).astype(int)
    for b, g in fwd.groupby(k):
        if len(g) >= MIN_ROWS_DIST:
            segs.append((f"d{b:02d}", g, "dist", b * BIN))
    if plan == "s2":
        state = np.where(v > 0.05, "push", np.where(v < -0.01, "back", "stop"))
        seen_back = np.cumsum(state == "back") > 0
        state = np.where((state == "stop") & ~seen_back, "stop1", np.where((state == "stop") & seen_back, "stop2", state))
        for st in ("stop1", "back", "stop2"):
            m = state == st
            if not m.any():
                continue
            g = run[m]
            tb = np.floor((g["t"] - g["t"].iloc[0]) / TBIN).astype(int)
            for b, gg in g.groupby(tb):
                if len(gg) < MIN_ROWS_TIME:
                    continue
                segs.append((f"{st}_{b:02d}", gg, st, None))
    return segs


def shape_values(grid_path, df, h0, segs):
    """区間ごとの形の特徴量（区間の時刻の範囲に入る格子の全時点の平均）"""
    snaps = HG.load(grid_path)
    off = float(df["sim_time"].iloc[0]) - snaps[0][0]
    g0 = snaps[0][4]
    st = df["sim_time"].to_numpy()
    pb = df["pile_back_offset"].to_numpy() if "pile_back_offset" in df else np.full(len(df), 0.5)
    feats = []
    for (t, ph, ex, ey, g) in snaps:
        te = t + off
        i = int(np.clip(np.searchsorted(st, te), 0, len(st) - 1))
        back = float(pb[i]) if np.isfinite(pb[i]) else 0.5
        f = HG.features(g, h0, ex, g0, back=back)
        feats.append((te, f["peak_height"] * 1e3, f["front_slope"], f["side_spill"] * 1e3))
    feats = np.array(feats)
    out = {}
    for name, g, kind, x0 in segs:
        if kind == "dist" and x0 < PILE_FRONT:
            continue
        lo, hi = g["sim_time"].min(), g["sim_time"].max()
        m = (feats[:, 0] >= lo) & (feats[:, 0] <= hi)
        if m.any():
            out[name] = np.nanmean(feats[m, 1:], axis=0)
        elif kind != "dist":
            # 格子は 0.52 秒おき（20 ms の刻みで 0.5 秒以上）なので、0.5 秒の時間の区切りには時点が入らないことがある。
            # そのときは区切りの中心から NEAREST 秒以内でいちばん近い時点を使う
            dt = np.abs(feats[:, 0] - (lo + hi) / 2)
            i = int(np.argmin(dt))
            if dt[i] <= NEAREST:
                out[name] = feats[i, 1:]
    return out


def load_plan(plan, use_shape=True):
    """エピソードごとに {チャンネル: {区間: 値}}、end、深さのずれを返す。点ごとにまとめる"""
    eps, info = {}, {"n": 0, "dev_over_stop": 0, "excluded": 0, "kinds": {}}
    for r in records(plan):
        path = os.path.join(r["_dir"], r["file"])
        df = pd.read_csv(path)
        rows = settled_cut_rows(df, allow_nonpositive=True)
        dev95 = float(np.percentile(rows["depth"] - rows["target_depth"], 95))
        info["n"] += 1
        info["dev_over_stop"] += dev95 > DEV_STOP
        if dev95 > MAX_DEV:
            info["excluded"] += 1
            continue
        segs = segments(df, plan)
        e = {c: {} for c in CH}
        for name, g, kind, x0 in segs:
            info["kinds"][name] = kind
            for c, (fn, *_rest) in CH.items():
                if fn is None or (c in FORCE and kind in ("back", "stop2")):
                    continue
                if c in FORCE and kind == "dist" and x0 < PILE_FRONT:
                    continue   # 盛土に当たる前は排土板が浮いていて力が 0（雑音も 0）
                e[c][name] = float(np.nanmean(fn(g)))
        if use_shape:
            gp = os.path.splitext(path)[0] + "_heightgrid.csv"
            if os.path.exists(gp):
                sv = shape_values(gp, df, float(r["ground_h0"]), segs)
                for name, vals in sv.items():
                    for c, v in zip(SHAPE, vals):
                        e[c][name] = float(v)
        run = df[df["phase"] == "running"]
        e["end"] = np.array([run[k].iloc[-1] for k in END])
        e["_dev95"] = dev95
        eps.setdefault(r["_pt"], []).append(e)
    return eps, info


def common_segments(eps, chan, keep):
    """そのチャンネルで、すべてのエピソードに有限の値がある区間（keep で区間の名前を絞る）"""
    names = None
    for v in eps.values():
        for e in v:
            s = {k for k, x in e[chan].items() if np.isfinite(x) and keep(k)}
            names = s if names is None else names & s
    return sorted(names or [])


def build(eps, group, keep, floor_scale):
    """観測行列（点ごと）と Σ（T55 と同じ作り方。区間の並びは名前の順）"""
    chans = [c for c in group if c != "end"]
    segs = {c: common_segments(eps, c, keep) for c in chans}
    chans = [c for c in chans if segs[c]]
    order = sorted({s for c in chans for s in segs[c]})
    pos = {s: i for i, s in enumerate(order)}
    comp = [(c, s) for c in chans for s in segs[c]]
    use_end = "end" in group
    X = {}
    for k, v in eps.items():
        X[k] = np.array([[e[c][s] for c, s in comp] + (list(e["end"]) if use_end else []) for e in v])
    base = X["base"]
    res = base - base.mean(axis=0)
    sd = res.std(axis=0, ddof=1)
    floors = np.array([CH[c][1] for c, s in comp] + (list(END.values()) if use_end else [])) * floor_scale
    sd_eff = np.sqrt(sd ** 2 + floors ** 2)
    nc = len(comp)
    idx = {cs: i for i, cs in enumerate(comp)}
    # 区間の AR(1)：同じチャンネルの隣り合う区間（並びで隣）の相関の平均（0 以上）
    lag1 = []
    for c in chans:
        ss = segs[c]
        for a, b in zip(ss[:-1], ss[1:]):
            x, y = res[:, idx[(c, a)]], res[:, idx[(c, b)]]
            if x.std() > 0 and y.std() > 0:
                lag1.append(np.corrcoef(x, y)[0, 1])
    ar = max(float(np.mean(lag1)) if lag1 else 0.0, 0.0)
    m = len(chans)
    Rch = np.eye(m)
    for i in range(m):
        for j in range(i + 1, m):
            common = sorted(set(segs[chans[i]]) & set(segs[chans[j]]))
            rr = [np.corrcoef(res[:, idx[(chans[i], s)]], res[:, idx[(chans[j], s)]])[0, 1] for s in common
                  if res[:, idx[(chans[i], s)]].std() > 0 and res[:, idx[(chans[j], s)]].std() > 0]
            Rch[i, j] = Rch[j, i] = float(np.mean(rr)) if rr else 0.0
    ci = {c: i for i, c in enumerate(chans)}
    R = np.eye(nc)
    for a, (c1, s1) in enumerate(comp):
        for b, (c2, s2) in enumerate(comp):
            if a != b:
                R[a, b] = Rch[ci[c1], ci[c2]] * ar ** abs(pos[s1] - pos[s2])
    w, V = np.linalg.eigh(R)
    R = (V * np.clip(w, 1e-6, None)) @ V.T
    D, Dn = sd[:nc], sd_eff[:nc]
    S = np.outer(D, D) * R + np.diag(Dn ** 2 - D ** 2)
    if use_end:
        k = len(END)
        S2 = np.zeros((nc + k, nc + k))
        S2[:nc, :nc] = S
        S2[nc:, nc:] = np.diag(sd_eff[nc:] ** 2)
        S = S2
    return X, S, ar, comp


def max_share(X, S, comp):
    """止める条件2 の目安：白色化した J（L⁻¹J、Σ = LLᵀ）の成分の2乗が F の対角に占める割合の最大と、その成分"""
    Lc = np.linalg.cholesky(S)
    names = comp + [("end", k) for k in END][: S.shape[0] - len(comp)]
    out = {}
    for n in DESIGN:
        Jn = sum(w * X[k].mean(axis=0) for k, w in DESIGN[n].items())
        z = np.linalg.solve(Lc, Jn) ** 2
        i = int(np.argmax(z))
        out[n] = (float(z[i] / z.sum()), "/".join(names[i]))
    return out


def subsets(plan, kinds):
    """案ごとの区間の絞り方：(名前, 区間の名前を選ぶ関数)"""
    out = [("すべての区間", lambda k: True)]
    if plan == "s1":
        out.append(("動きの区間（4.0 m 以降）", lambda k: kinds.get(k) == "dist" and int(k[1:]) * BIN >= 4.0))
    if plan == "s2":
        out += [("動きの区間（停止・後退・最後の停止）", lambda k: kinds.get(k) in ("stop1", "back", "stop2")),
                ("停止の区間だけ（stop1）", lambda k: kinds.get(k) == "stop1"),
                ("後退の区間だけ（back・stop2）", lambda k: kinds.get(k) in ("back", "stop2"))]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plans", nargs="+", default=["s0", "s1", "s2"])
    ap.add_argument("--floor-scale", type=float, default=1.0)
    ap.add_argument("--nboot", type=int, default=1000)
    ap.add_argument("--no-shape", action="store_true")
    ap.add_argument("--report")
    ap.add_argument("--json", help="結果の数値を JSON で書き出す")
    a = ap.parse_args()
    L = [f"# T56 ふるい分けの実験：案 × チャンネルの組（雑音の下限 ×{a.floor_scale:g}）", ""]
    J = {}
    for plan in a.plans:
        eps, info = load_plan(plan, not a.no_shape)
        n = {k: len(v) for k, v in sorted(eps.items())}
        L += [f"## {plan}", "",
              f"記録 {info['n']} 本（深さのずれの 95% 点 > {DEV_STOP * 100:.0f} cm：{info['dev_over_stop']} 本、"
              f"> {MAX_DEV * 100:.0f} cm で除いた：{info['excluded']} 本）。点ごと：" + "、".join(f"{k} {v}" for k, v in n.items()), ""]
        if any(p not in eps for p in POINTS):
            L += ["点が足りない", ""]
            continue
        # 基準の点での pile_volume_vis と _wide のばらつき
        sdv = {}
        for c in ("pvis", "pvisw"):
            ss = common_segments(eps, c, lambda k: True)
            arr = np.array([[e[c][s] for s in ss] for e in eps["base"]])
            sdv[c] = (float(np.sqrt(np.mean(arr.std(axis=0, ddof=1) ** 2))), float(np.mean(arr)))
        L += [f"基準の区切りの平均の標準偏差（区間の RMS）：pile_volume_vis {sdv['pvis'][0]:.1f} L（平均 {sdv['pvis'][1]:.0f} L）、"
              f"pile_volume_vis_wide {sdv['pvisw'][0]:.1f} L（平均 {sdv['pvisw'][1]:.0f} L）", ""]
        for sname, keep in subsets(plan, info["kinds"]):
            L += [f"### {plan}：{sname}", "",
                  "| 組 | 成分 | c：p / 水増し÷F / 信号÷sd / 判定 | ρ：p / 水増し÷F / 信号÷sd / 判定 | cos（F そのまま） | cos（水増しを引いた対角） | 相関（F そのまま） | 相関 ブートストラップ 5/50/95% | 正定値 | 下限 c・ρ（2つ同時） | 下限 c・ρ（1つだけ） | κ の最大 | AR | 1成分の寄与の最大 c・ρ |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
            for gname, g in GROUPS:
                X, S, ar, comp = build(eps, g, keep, a.floor_scale)
                if S.shape[0] == 0:
                    L.append(f"| {gname} | 0 | | | | | | | | | | | | |")
                    continue
                r = analyse(X, S, a.nboot)
                share = max_share(X, S, comp)
                cell = lambda nm: (f"{r['out'][nm]['p']:.3g} / {r['out'][nm]['infl_ratio']:.2f} / {r['out'][nm]['sig_sd']:.2f} / "
                                   f"{'○' if r['out'][nm]['ok'] else '×'}")
                bc = r["boot_corr"]
                km = max(r["kappa"].values())
                L.append(f"| {gname} | {r['d']} | {cell('c')} | {cell('ρ')} | {r['cos']:+.3f} | {r['cos_sig']:+.3f} | {r['corr']:+.3f} | "
                         f"{bc[0]:+.2f} / {bc[1]:+.2f} / {bc[2]:+.2f} | {r['pd_frac']:.0%} | {r['lb']['c']:.3f}・{r['lb']['ρ']:.3f} | "
                         f"{r['lb1']['c']:.3f}・{r['lb1']['ρ']:.3f} | {km:.2f} | {ar:.2f} | {share['c'][0]:.0%} {share['c'][1]}・{share['ρ'][0]:.0%} {share['ρ'][1]} |")
                J[f"{plan}|{sname}|{gname}"] = dict(d=r["d"], cos=r["cos"], cos_sig=r["cos_sig"], corr=r["corr"], boot=list(map(float, bc)),
                                                    pd=r["pd_frac"], lb=r["lb"], lb1=r["lb1"], kappa=km, share=share,
                                                    ok={k: bool(v["ok"]) for k, v in r["out"].items()},
                                                    p={k: v["p"] for k, v in r["out"].items()},
                                                    infl={k: v["infl_ratio"] for k, v in r["out"].items()},
                                                    sig={k: float(v["sig_sd"]) for k, v in r["out"].items()})
            L.append("")
    L += ["注：cos・相関・判定は T55（check_channels_pile_push.py）と同じ定義。2つのパラメータでは相関（F そのまま）= −cos（F そのまま）。"
          "下限は範囲比（c 30 kPa、ρ 700 kg/m³）。κ は点ごとの雑音の水増しの係数の最大。"
          "1成分の寄与は、白色化した J の成分の2乗が F の対角に占める割合の最大（止める条件2 の目安）。"]
    txt = "\n".join(L)
    print(txt)
    if a.report:
        open(a.report, "w", encoding="utf-8").write(txt + "\n")
    if a.json:
        json.dump(J, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)


if __name__ == "__main__":
    main()
