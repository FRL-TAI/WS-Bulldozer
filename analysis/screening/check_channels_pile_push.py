"""
T55-6：既存の pile_push の記録（ex_ident_pile_push_* の基準・c±1.5 kPa・ρ±70）から、
力以外のチャンネルについて c と ρ の J を求め、白色化した cos(J_c, J_ρ) と c–ρ の相関を力と比べる。

置き場所: analysis/screening/check_channels_pile_push.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/screening/check_channels_pile_push.py --set force  [--report 結果.md]   # phase1 の記録（基準 15・c 各 6・ρ 各 8）
  python3 analysis/screening/check_channels_pile_push.py --set t31    [--report 結果.md]   # T31 の記録（基準 5・各 3。粒子を含む高さの列あり）
  --floor-scale 0.5 / 2 で雑音の下限を倍にする。

観測：距離 0.625 m ごとの区切り（phase1 の pile_push と同じ 1〜22。走り出し・目標の変化から 1.5 秒を除く）の平均。
  T31 の記録では、エピソードの終わりの地形の3成分（vis_net_pos・vis_net_neg・pile_volume_vis）も「end」チャンネルとして使う。
Σ：基準の繰り返しから、成分ごとの標準偏差 sd に雑音の下限 floor を足し（√(sd²+floor²)）、
  区切りの間は AR(1)（グループ内のチャンネルの lag1 相関の平均、0 以上）、同じ区切りのチャンネル間は基準の相関（区切りで平均）とする。
  Σ = D (R_ch ⊗ R_ar) D。end チャンネルは区切りの相関なし。
J：中心差分（範囲の幅で正規化。c は 3 kPa / 30 kPa、ρ は 140 / 700。phase1 §5 と同じ）。
出力：グループごとに、各パラメータの χ²（κ 込み）の p、水増し ÷ F、信号 ÷ ブートストラップの標準偏差（§5 の3条件）、
  白色化した cos(J_c, J_ρ)、F の点推定からの c–ρ の相関と下限（範囲比。2つ同時）、ブートストラップの相関の 5〜95% と正定値の割合。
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
sys.path.insert(0, os.path.join(HERE, "..", "validation"))
from check_physics import BIN, settled_cut_rows   # noqa: E402

PREFIX = "ex_ident_pile_push_"
BINS = list(range(1, 23))
MAX_DEV = 0.10
R_SPROCKET = 0.352    # 起動輪の半径 [m]（関門5）
DESIGN = {"c": {"c_p1p5": 1 / 0.1, "c_m1p5": -1 / 0.1}, "ρ": {"rho_p70": 1 / 0.2, "rho_m70": -1 / 0.2}}
SETS = {
    "force": ["data/phase1/pile_push/run_20261117_154739_phi", "data/phase1/pile_push/run_20261117_162538_c_rho",
              "data/phase1/pile_push/run_20261117_170026_rho_add"],
    "t31": ["data/phase1/compaction_track/pile_push/run_*"],
}

# チャンネル：名前 → (区切りの平均に使う列を作る関数, 雑音の下限（区切りの平均の標準偏差）, 単位, 下限の根拠)
CH = {
    "Fx":    (lambda r: -r["F_total_x"] / 1e3, 0.0, "kN", "力（phase1 と同じ。下限なし）"),
    "Fz":    (lambda r: -r["F_total_z"] / 1e3, 0.0, "kN", "力（phase1 と同じ。下限なし）"),
    "drive": (lambda r: (r["right_track_effort"] + r["left_track_effort"]) / R_SPROCKET / 1e3, 0.5, "kN", "走行モータの差圧から求める駆動力：差圧計 0.5%FS 相当"),
    "lift":  (lambda r: r["lift_joint_effort"] / 1e3, 0.3, "kN", "リフトの保持力：シリンダ圧の圧力計 0.5%FS 相当"),
    "tilt":  (lambda r: r["tilt_joint_effort"] / 1e3, 0.3, "kN", "チルトの保持力：同上"),
    "liftpos": (lambda r: r["lift_joint_pos"] * 1e3, 0.5, "mm（関節の値×1e3）", "ストロークセンサの分解能 約 0.5 mm"),
    "pitch": (lambda r: np.degrees(r["pitch"]), 0.02, "deg", "IMU の傾斜（区切り 1.25 s の平均）0.02°"),
    "zbody": (lambda r: r["z"] * 1e3, 10.0, "mm", "RTK-GNSS の高さ 約 1 cm"),
    "speed": (lambda r: r["v_forward"] * 1e3, 5.0, "mm/s", "対地速度（RTK-GNSS / 履帯の回転）区切りの平均 5 mm/s"),
    "prof":  (lambda r: r[[c for c in r.columns if c.startswith("ground_profile_")]].max(axis=1) * 1e3, 10.0, "mm",
              "前方の地形の高さの最大（粒子を含まない）。LiDAR の距離の精度 約 1 cm"),
    "vis025": (lambda r: r["ground_vis_025cm"] * 1e3, 10.0, "mm", "刃先の前 25 cm の粒子を含む高さ。LiDAR 約 1 cm"),
    "vis050": (lambda r: r["ground_vis_050cm"] * 1e3, 10.0, "mm", "刃先の前 50 cm の粒子を含む高さ。LiDAR 約 1 cm"),
    "pvis":  (lambda r: r["pile_volume_vis"] * 1e3, 5.0, "L", "粒子を含む高さ場から求める山の体積。LiDAR 1 cm × 面積 約 0.5 m² → 5 L"),
}
END = {"vis_net_pos": 0.01, "vis_net_neg": 0.01, "pile_volume_vis": 0.005}   # m³（T26 の地形の3成分。下限 = 1 cm × 1 m² 程度）
GROUPS = {
    "force": [["Fx", "Fz"], ["drive"], ["lift"], ["tilt"], ["liftpos"], ["pitch"], ["zbody"], ["speed"], ["prof"],
              ["drive", "lift", "tilt"], ["pitch", "zbody", "speed", "liftpos"],
              ["Fx", "Fz", "pitch", "zbody", "speed", "liftpos", "prof"],
              ["Fx", "Fz", "drive", "lift", "tilt", "liftpos", "pitch", "zbody", "speed", "prof"]],
    "t31": [["Fx", "Fz"], ["drive"], ["lift"], ["pitch"], ["speed"], ["vis025"], ["vis050"], ["pvis"], ["end"],
            ["vis025", "vis050", "pvis"], ["Fx", "Fz", "end"], ["Fx", "Fz", "vis025", "vis050", "pvis", "end"],
            ["Fx", "Fz", "drive", "lift", "pitch", "speed", "vis025", "vis050", "pvis", "end"]],
}


def files(dirs):
    out = []
    for p in dirs:
        for d in sorted(glob.glob(p)):
            j = os.path.join(d, "episodes.jsonl")
            if not os.path.exists(j):
                continue
            for line in open(j, encoding="utf-8"):
                r = json.loads(line) if line.strip() else None
                if r and str(r.get("status")) == "ok" and r["episode_name"].startswith(PREFIX):
                    out.append((r["episode_name"][len(PREFIX):], os.path.join(d, r["file"])))
    return out


def episode(path, chans):
    df = pd.read_csv(path)
    rows = settled_cut_rows(df)
    if rows is None:
        return None
    dev95 = float(np.percentile(np.abs(rows["depth"] - rows["target_depth"]), 95))
    k = np.floor(rows["distance"] / BIN).astype(int)
    out = {}
    for c in chans:
        if c == "end":
            continue
        v = CH[c][0](rows)
        out[c] = v.groupby(k).mean().reindex(BINS).to_numpy()
    run = df[df["phase"] == "running"]
    if all(e in df.columns for e in END):
        out["end"] = np.array([run[e].iloc[-1] for e in END])
    return out, dev95


def load(set_name):
    need = sorted({c for g in GROUPS[set_name] for c in g})
    eps = {}
    for pt, path in files(SETS[set_name]):
        if pt not in ("base", *DESIGN["c"], *DESIGN["ρ"]):
            continue
        r = episode(path, need)
        if r is None or r[1] > MAX_DEV:
            continue
        eps.setdefault(pt, []).append(r[0])
    return eps


def build(eps, group, floor_scale):
    """グループの観測行列（点ごと）と Σ"""
    chans = [c for c in group if c != "end"]
    nb = len(BINS)
    X = {k: np.array([np.concatenate([e[c] for c in chans] + ([e["end"]] if "end" in group else [])) for e in v])
         for k, v in eps.items()}
    base = X["base"]
    res = base - base.mean(axis=0)
    sd = res.std(axis=0, ddof=1)
    floors = np.concatenate([np.full(nb, CH[c][1]) for c in chans] + ([np.array(list(END.values()))] if "end" in group else []))
    sd_eff = np.sqrt(sd ** 2 + (floor_scale * floors) ** 2)
    # 区切りの AR(1)
    lag1 = []
    for i, c in enumerate(chans):
        for b in range(nb - 1):
            a, bb = res[:, i * nb + b], res[:, i * nb + b + 1]
            if a.std() > 0 and bb.std() > 0:
                lag1.append(np.corrcoef(a, bb)[0, 1])
    ar = max(float(np.mean(lag1)) if lag1 else 0.0, 0.0)
    m = len(chans)
    Rch = np.eye(m)
    for i in range(m):
        for j in range(i + 1, m):
            rr = [np.corrcoef(res[:, i * nb + b], res[:, j * nb + b])[0, 1] for b in range(nb)
                  if res[:, i * nb + b].std() > 0 and res[:, j * nb + b].std() > 0]
            Rch[i, j] = Rch[j, i] = float(np.mean(rr)) if rr else 0.0
    # 下限を足した分、チャンネル間の相関を薄める（相関は sim の雑音の分だけ）
    idx = np.arange(nb)
    S = np.zeros((0, 0))
    if m:
        R = np.kron(Rch, ar ** np.abs(idx[:, None] - idx[None, :]))
        # 相関の行列が正定値になるように固有値を切る
        w, V = np.linalg.eigh(R)
        R = (V * np.clip(w, 1e-6, None)) @ V.T
        D = sd[: m * nb]
        Dn = sd_eff[: m * nb]
        S = np.outer(D, D) * R + np.diag(Dn ** 2 - D ** 2)
    if "end" in group:
        k = len(END)
        S2 = np.zeros((m * nb + k, m * nb + k))
        S2[: m * nb, : m * nb] = S
        S2[m * nb:, m * nb:] = np.diag(sd_eff[m * nb:] ** 2)
        S = S2
    return X, S, ar, sd, floors * floor_scale


def analyse(X, S, nboot=1000, seed=0):
    rng = np.random.default_rng(seed)
    Sinv = np.linalg.inv(S)
    d = S.shape[0]
    nrep = {k: len(v) for k, v in X.items()}
    kappa = {}
    for k, x in X.items():
        r = x - x.mean(axis=0)
        kappa[k] = float(np.mean([v @ Sinv @ v for v in r])) / (d * (len(x) - 1) / len(x))
    names = list(DESIGN)
    J = {n: sum(w * X[k].mean(axis=0) for k, w in DESIGN[n].items()) for n in names}
    infl = {n: d * sum(w ** 2 * kappa[k] / nrep[k] for k, w in DESIGN[n].items()) for n in names}
    Jm = np.column_stack([J[n] for n in names])
    F = Jm.T @ Sinv @ Jm
    out = {}
    for i, n in enumerate(names):
        chi2 = F[i, i] / (infl[n] / d)
        out[n] = dict(F=F[i, i], p=float(stats.chi2.sf(chi2, d)), infl_ratio=infl[n] / F[i, i])
    cos = F[0, 1] / math.sqrt(F[0, 0] * F[1, 1])
    # 水増しを引いた対角での cos（c と ρ の差分は点を共有しないので、非対角は水増しされない）。雑音で |cos| > 1 になりうる
    s0, s1 = F[0, 0] - infl[names[0]], F[1, 1] - infl[names[1]]
    cos_sig = F[0, 1] / math.sqrt(s0 * s1) if s0 > 0 and s1 > 0 else math.nan
    Finv = np.linalg.inv(F)
    corr = Finv[0, 1] / math.sqrt(Finv[0, 0] * Finv[1, 1])
    lb = {n: math.sqrt(Finv[i, i]) for i, n in enumerate(names)}
    lb1 = {n: 1 / math.sqrt(F[i, i]) for i, n in enumerate(names)}
    # ブートストラップ（点ごとに選び直す）：信号（F − 水増し）の標準偏差と、水増しを引いた F の相関
    sig = {n: [] for n in names}
    corrs, pd_cnt = [], 0
    for _ in range(nboot):
        Xb = {k: X[k][rng.integers(0, len(X[k]), len(X[k]))] for k in X}
        Jb = {n: sum(w * Xb[k].mean(axis=0) for k, w in DESIGN[n].items()) for n in names}
        vb = {}
        for n in names:
            v = 0.0
            for k, w in DESIGN[n].items():
                r = Xb[k] - Xb[k].mean(axis=0)
                nk = len(r)
                v += w ** 2 * float(np.mean([x @ Sinv @ x for x in r])) * nk / (nk - 1) / nk
            vb[n] = v
        Mb = np.column_stack([Jb[n] for n in names])
        Fb = Mb.T @ Sinv @ Mb - np.diag([vb[n] for n in names])
        for i, n in enumerate(names):
            sig[n].append(Fb[i, i])
        if np.all(np.linalg.eigvalsh(Fb) > 0):
            pd_cnt += 1
            Fi = np.linalg.inv(Fb)
            corrs.append(Fi[0, 1] / math.sqrt(Fi[0, 0] * Fi[1, 1]))
    for i, n in enumerate(names):
        s = F[i, i] - infl[n]
        out[n]["sig_sd"] = s / np.std(sig[n], ddof=1)
        out[n]["ok"] = out[n]["p"] < 0.05 and out[n]["infl_ratio"] < 0.5 and out[n]["sig_sd"] >= 2
    Fk = F - np.diag([infl[n] for n in names])
    corr_k = math.nan
    if np.all(np.linalg.eigvalsh(Fk) > 0):
        Fi = np.linalg.inv(Fk)
        corr_k = Fi[0, 1] / math.sqrt(Fi[0, 0] * Fi[1, 1])
    return dict(d=d, out=out, cos=cos, cos_sig=cos_sig, corr=corr, corr_k=corr_k, lb=lb, lb1=lb1, nrep=nrep, kappa=kappa,
                boot_corr=(np.percentile(corrs, [5, 50, 95]) if corrs else [math.nan] * 3), pd_frac=pd_cnt / nboot)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=list(SETS), default="force")
    ap.add_argument("--floor-scale", type=float, default=1.0)
    ap.add_argument("--nboot", type=int, default=1000)
    ap.add_argument("--report")
    a = ap.parse_args()
    eps = load(a.set)
    L = [f"# T55-6 既存の pile_push の記録でのチャンネルごとの c・ρ の J（--set {a.set}、雑音の下限 ×{a.floor_scale:g}）", ""]
    L.append("回数：" + "、".join(f"{k} {len(v)}" for k, v in sorted(eps.items())) + f"（深さのずれの 95% 点 > {MAX_DEV} m を除いた）")
    L.append("")
    # チャンネルごとの基準の雑音と J の大きさ
    L += ["## チャンネルごとの雑音（基準の区切りの標準偏差の RMS）と J（範囲比あたり、区切りの RMS）", "",
          "| チャンネル | 単位 | sim の雑音 | 下限 | J_c | J_ρ | 下限の根拠 |", "|---|---|---|---|---|---|---|"]
    for c in sorted({c for g in GROUPS[a.set] for c in g}):
        X, S, ar, sd, fl = build(eps, [c], a.floor_scale)
        Jc = sum(w * X[k].mean(axis=0) for k, w in DESIGN["c"].items())
        Jr = sum(w * X[k].mean(axis=0) for k, w in DESIGN["ρ"].items())
        rms = lambda v: float(np.sqrt(np.nanmean(v ** 2)))
        unit = "m³" if c == "end" else CH[c][2]
        why = "地形の3成分の下限 1 cm × 1 m²" if c == "end" else CH[c][3]
        L.append(f"| {c} | {unit} | {rms(sd):.4g} | {rms(fl):.3g} | {rms(Jc):.4g} | {rms(Jr):.4g} | {why} |")
    L += ["", "## グループごとの判定・cos・相関", "",
          "| チャンネル | 成分 | c：p / 水増し÷F / 信号÷sd / 判定 | ρ：p / 水増し÷F / 信号÷sd / 判定 | cos(J_c,J_ρ) 白色化 | cos（水増しを引いた対角） | 相関（F そのまま） | 相関（水増しを引いた F） | 相関 ブートストラップ 5/50/95% | 正定値 | 下限 c・ρ（2つ同時） | 下限 c・ρ（1つだけ） | AR |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in GROUPS[a.set]:
        X, S, ar, sd, fl = build(eps, g, a.floor_scale)
        if any(np.isnan(x).any() for x in X.values()):
            L.append(f"| {'+'.join(g)} | 欠けあり | | | | | | | | | | | |")
            continue
        r = analyse(X, S, a.nboot)
        cell = lambda n: (f"{r['out'][n]['p']:.3g} / {r['out'][n]['infl_ratio']:.2f} / {r['out'][n]['sig_sd']:.2f} / "
                          f"{'○' if r['out'][n]['ok'] else '×'}")
        bc = r["boot_corr"]
        L.append(f"| {'+'.join(g)} | {r['d']} | {cell('c')} | {cell('ρ')} | {r['cos']:+.3f} | {r['cos_sig']:+.3f} | {r['corr']:+.3f} | {r['corr_k']:+.3f} | "
                 f"{bc[0]:+.2f} / {bc[1]:+.2f} / {bc[2]:+.2f} | {r['pd_frac']:.0%} | {r['lb']['c']:.3f}・{r['lb']['ρ']:.3f} | "
                 f"{r['lb1']['c']:.3f}・{r['lb1']['ρ']:.3f} | {ar:.2f} |")
    L += ["", "注：cos は F（そのまま）から。F（そのまま）の対角は雑音で水増しされるので、弱いチャンネルを足すほど |cos| は小さく見える。信号どうしの向きは「水増しを引いた対角」の cos で見る（雑音で |cos| > 1 になりうる、nan は対角が負）。2つのパラメータでは相関（F そのまま）= −cos。下限は範囲比（c 30 kPa、ρ 700 kg/m³）。",
          "判定は phase1 §5 の3条件（p < 0.05、水増し ÷ F < 0.5、信号 ÷ ブートストラップの標準偏差 ≥ 2）。"]
    txt = "\n".join(L)
    print(txt)
    if a.report:
        open(a.report, "w", encoding="utf-8").write(txt + "\n")


if __name__ == "__main__":
    main()
