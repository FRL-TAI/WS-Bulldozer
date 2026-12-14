"""
T77：新しい範囲（c 0〜10 kPa・φ 25〜45°）の中の複数の基準点で、確定した推定の作業（12 cm・L = 8.125 m）の
(c, φ) の同定可能性を求める。

置き場所: analysis/design/check_t77.py
使い方:
  cd /workspaces/ws-bulldozer
  python3 analysis/design/check_t77.py [--refs dirt_1 c2f30 c8f30 c8f40 c5f35] [--boot 1000] \
      [--report data/design/t77/report_t77.md] [--fig data/design/t77/fig_t77_map.png]

notes：decisions/2026-12-15_cとφの想定範囲をc0〜10kPa・φ25〜45°に改める.md、
       decisions/2026-12-15_新しい範囲で同定可能性の検証・学習データ・推論のノードを作り直す.md、handoff/NEXT.md の T77

記録：dirt_1 は T61（data/design/t60・t61 の ex_design_d12_<点>）、新しい基準点は T77（data/design/t77 の
ex_design_d12_<基準点>_<点>）。行の選び方・区切り・力の Σ と J・地形の観測・判定・ブートストラップは check_t61.py の
関数をそのまま使う（L = 8.125 m、区切り 12 で終わる地形の観測）。

下限の正規化：check_t61 の関数は前の範囲の幅（φ 25°、c 30 kPa）で正規化するので、絶対値（°・kPa）に直してから
新しい範囲の幅（φ 20°、c 10 kPa）で割る。判定（χ² の p・水増し ÷ F・信号 ÷ 標準偏差）と相関は正規化によらない。
"""
import argparse
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_t60 as t60                      # noqa: E402
import check_t61 as t61                      # noqa: E402
from check_physics import BIN                # noqa: E402

WS = t60.WS
L = 8.125
OLD_W = np.array([25.0, 30.0])               # φ [°]・c [kPa]（check_t61 の正規化）
NEW_W = np.array([20.0, 10.0])
TARGET_PHI_DEG = 5.0
EXCLUDE_DEV = None   # --exclude-dev：L までの深さのずれの 95% 点がこの値 [m] を超える記録を除く（確かめ用）
REFS = {   # キー → (c [kPa], φ [°], 記録の置き場所, エピソード名の接頭辞)
    "dirt_1": (2.1, 39.98, ["data/design/t60/run_*", "data/design/t61/run_*"], "ex_design_d12_"),
    "c2f30": (2.0, 30.0, ["data/design/t77/run_*"], "ex_design_d12_c2f30_"),
    "c8f30": (8.0, 30.0, ["data/design/t77/run_*"], "ex_design_d12_c8f30_"),
    "c8f40": (8.0, 40.0, ["data/design/t77/run_*"], "ex_design_d12_c8f40_"),
    "c5f35": (5.0, 35.0, ["data/design/t77/run_*"], "ex_design_d12_c5f35_"),
}


def load_ref(key):
    """check_t61.load_depth と同じ中身を、基準点ごとの置き場所・接頭辞で読む。深さのずれは L までの行で求める"""
    _, _, pats, prefix = REFS[key]
    t61.PATTERNS = pats
    chans = {**t60.FORCE, **{m: v[0] for m, v in t60.MEAS.items()}}
    eps, info = {}, []
    for pt, path, r in t61.records(prefix):
        if pt not in t61.POINTS:
            continue
        if str(r.get("status")) != "ok" or path is None:
            info.append(dict(pt=pt, status=str(r.get("status"))))
            continue
        df = pd.read_csv(path)
        rows, ndrop, _ = t60.select_rows(df, 0.12)
        if rows is None or not len(rows):
            info.append(dict(pt=pt, status="no_rows"))
            continue
        rr = rows[rows["distance"] <= L + 1e-9]
        run = df[(df["phase"] == "running") & (df["distance"] <= L)]
        fw = run[run["cmd_vx"] > 0.05]
        info.append(dict(pt=pt, status="ok", dropped=ndrop,
                         dev95=float(np.percentile(np.abs(rr["depth"] - rr["target_depth"]), 95)),
                         stall=float((fw["v_forward"] < 0.2 * fw["cmd_vx"]).mean()) if len(fw) else math.nan,
                         dist=float(df[df["phase"] == "running"]["distance"].max())))
        if EXCLUDE_DEV is not None and info[-1]["dev95"] > EXCLUDE_DEV:
            info[-1]["excluded"] = True
            continue
        k = np.floor(rows["distance"] / BIN).astype(int)
        e = {c: f(rows).groupby(k).mean() for c, f in chans.items()}
        for c in t61.TOBS:
            e[c] = rows[c].groupby(k).mean()
        e["depth"] = rows["depth"].groupby(k).mean()
        e["end"] = np.array([df.iloc[-1][c] for c in t61.TOBS], float)
        eps.setdefault(pt, []).append(e)
    return eps, info


def conv(v, i):
    """check_t61 の範囲比 → (絶対値, 新しい範囲比)"""
    a = v * OLD_W[i]
    return a, a / NEW_W[i]


def bound_cells(r, i, unit):
    q = r["q"][:, i]
    if r["pd0"]:
        a, n = conv(r["joint0"][i], i)
        pt = f"{n:.3f}（{a:.2f} {unit}）"
    else:
        pt = "正定値でない"
    lo, hi = conv(q[0], i)[1], conv(q[2], i)[1]
    loa, hia = conv(q[0], i)[0], conv(q[2], i)[0]
    return f"{pt}［{lo:.3f}〜{hi:.3f}／{loa:.2f}〜{hia:.2f} {unit}］"


def main():
    ap = argparse.ArgumentParser(description="T77：新しい範囲の基準点での (c, φ) の同定可能性")
    ap.add_argument("--refs", nargs="+", default=list(REFS))
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument("--boot-ref", type=int, default=500)
    ap.add_argument("--report")
    ap.add_argument("--fig")
    ap.add_argument("--exclude-dev", type=float, help="確かめ用：L までの深さのずれの 95% 点がこの値 [m] を超える記録を除く")
    a = ap.parse_args()
    global EXCLUDE_DEV
    EXCLUDE_DEV = a.exclude_dev

    out = []
    p = out.append
    p("# T77 新しい範囲の基準点での (c, φ) の同定可能性（深さ 12 cm・L = 8.125 m）\n")
    p("主の組は実機で測れる力＋地形（組A）。check_t61.py の関数で求め、下限は絶対値に直して新しい範囲の幅（φ 20°、c 10 kPa）で割った。"
      "判定のセルは「χ² の p / 水増し ÷ F / 信号 ÷ 標準偏差 / 判定」。下限は「点推定の範囲比（絶対値）［正定値の標本の 16〜84%：範囲比／絶対値］」。\n")

    res, infos = {}, {}
    for key in a.refs:
        eps, info = load_ref(key)
        infos[key] = info
        if not all(k in eps for k in t61.POINTS):
            p(f"（{key}：点がそろっていない。{ {k: len(v) for k, v in eps.items()} }）\n")
            continue
        bins = t61.common_bins(eps)
        bL = [b for b in bins if (b + 1) * BIN <= L + 1e-9]
        if (bL[-1] + 1) * BIN < L - 1e-9:
            p(f"（{key}：区切りが {(bL[-1] + 1) * BIN:.3f} m までしかない）\n")
            continue
        Tt = t61.terrain_task(eps, bL[-1])
        r = {"bins": (bL[0], bL[-1]), "n": {k: len(eps[k]) for k in t61.POINTS}}
        for sc in (1.0, 0.5, 2.0):
            Tm = t61.force_task(eps, bL, "meas", sc)
            r[("meas+terr", sc)] = t61.analyse([Tm, Tt], a.boot if sc == 1.0 else a.boot_ref)
            if sc == 1.0:
                r[("meas", sc)] = t61.analyse([Tm], a.boot_ref)
                r[("terr", sc)] = t61.analyse([Tt], a.boot_ref)
        Tf = t61.force_task(eps, bL, "force", 1.0)
        r[("force+terr", 1.0)] = t61.analyse([Tf, Tt], a.boot_ref)
        res[key] = r

    # ---- 1. 収集
    p("## 1. 収集\n")
    p("深さのずれの 95% 点と失速の行は、L = 8.125 m までの行（check_t60.select_rows の行）で求めた。\n")
    p("| 基準点 | (c [kPa], φ [°]) | ok | ok でない | 点ごとの本数（base・φ−・φ+・c−・c+） | ±1 cm の規則で除いた行 | 深さのずれの 95% 点 中央値・最大 [cm]（4 cm 超） | 失速の行（最大） | 使う区切り |")
    p("|---|---|---|---|---|---|---|---|---|")
    for key in a.refs:
        c, phi = REFS[key][:2]
        info = infos[key]
        ok = [i for i in info if i["status"] == "ok"]
        ng = [i for i in info if i["status"] != "ok"]
        dv = np.array([i["dev95"] for i in ok]) if ok else np.array([math.nan])
        st = np.array([i["stall"] for i in ok]) if ok else np.array([math.nan])
        dr = sum(i["dropped"] for i in ok)
        nex = sum(1 for i in ok if i.get("excluded"))
        nn = "・".join(str(sum(1 for i in ok if i["pt"] == k)) for k in t61.POINTS)
        bins = res[key]["bins"] if key in res else ("—", "—")
        p(f"| {key} | ({c:g}, {phi:g}) | {len(ok)} | {len(ng)}{'（' + '、'.join(sorted({i['status'] for i in ng})) + '）' if ng else ''} | {nn} | {dr} | "
          f"{np.median(dv) * 100:.2f}・{dv.max() * 100:.2f}（{int((dv > 0.04).sum())}） | {np.nanmax(st):.1%} | {bins[0]}〜{bins[1]}{f'（除いた記録 {nex}）' if nex else ''} |")
    p("")

    # ---- 2. 主の組
    p("## 2. 実機で測れる力＋地形（組A）、雑音の下限 ×1\n")
    p("「力の割合」は水増しを引いた F_φφ のうち力の作業の分。「φ ≤ 5°」は c・φ ともに ○ かつ φ の下限（点推定）≤ 5°（括弧は 84% 点）。\n")
    p("| 基準点 | 成分 | c | φ | 下限 c | 下限 φ | c–φ の相関 | 正定値の標本 | F_φφ の力の割合 | φ ≤ 5°（点・84%） |")
    p("|---|---|---|---|---|---|---|---|---|---|")
    verdict = {}
    for key, rr in res.items():
        r = rr[("meas+terr", 1.0)]
        share = r["Fs_each"][0][0, 0] / r["Fs"][0, 0] if r["Fs"][0, 0] > 0 else math.nan
        both = t61.both_ok(r)
        phi_abs = conv(r["joint0"][0], 0)[0] if r["pd0"] else math.inf
        phi84 = conv(r["q"][2, 0], 0)[0]
        verdict[key] = (both and phi_abs <= TARGET_PHI_DEG, both and phi84 <= TARGET_PHI_DEG)
        p(f"| {key} | {r['d']} | {t61.cell(r, 'c')} | {t61.cell(r, 'φ')} | {bound_cells(r, 1, 'kPa')} | {bound_cells(r, 0, '°')} | "
          f"{r['corr']:+.2f} | {r['pdfrac']:.0%} | {share:.0%} | {'○' if verdict[key][0] else '×'}・{'○' if verdict[key][1] else '×'} |")
    p("")

    # ---- 3. 雑音の下限の倍率
    p("## 3. 力の雑音の下限の倍率（実機で測れる力＋地形）\n")
    p("| 基準点 | 倍率 | 判定 c・φ | 下限 c（範囲比・kPa） | 下限 φ（範囲比・°） | c–φ の相関 |")
    p("|---|---|---|---|---|---|")
    for key, rr in res.items():
        for sc in (0.5, 1.0, 2.0):
            r = rr[("meas+terr", sc)]
            ok = ("○" if r["par"]["c"]["ok"] else "×") + ("○" if r["par"]["φ"]["ok"] else "×")
            if r["pd0"]:
                ca, cn = conv(r["joint0"][1], 1)
                fa, fn = conv(r["joint0"][0], 0)
                p(f"| {key} | ×{sc:g} | {ok} | {cn:.3f}・{ca:.2f} | {fn:.3f}・{fa:.2f} | {r['corr']:+.2f} |")
            else:
                p(f"| {key} | ×{sc:g} | {ok} | 正定値でない | 正定値でない | {r['corr']:+.2f} |")
    p("")

    # ---- 4. 参考の組
    p("## 4. 参考の組（雑音の下限 ×1）：力と地形のどちらの情報か\n")
    p("| 基準点 | 組 | c | φ | 下限 c（範囲比・kPa） | 下限 φ（範囲比・°） | c–φ の相関 |")
    p("|---|---|---|---|---|---|---|")
    lab = {"meas+terr": "実機で測れる力＋地形", "meas": "実機で測れる力だけ", "terr": "地形だけ", "force+terr": "−F_x・−F_z＋地形"}
    for key, rr in res.items():
        for g in ("meas+terr", "meas", "terr", "force+terr"):
            r = rr[(g, 1.0)]
            if r["pd0"]:
                ca, cn = conv(r["joint0"][1], 1)
                fa, fn = conv(r["joint0"][0], 0)
                bc, bf = f"{cn:.3f}・{ca:.2f}", f"{fn:.3f}・{fa:.2f}"
            else:
                bc = bf = "正定値でない"
            p(f"| {key} | {lab[g]} | {t61.cell(r, 'c')} | {t61.cell(r, 'φ')} | {bc} | {bf} | {r['corr']:+.2f} |")
    p("")

    # ---- 5. 信号の大きさ
    p("## 5. 信号の大きさ（水増しを引いた F の対角、前の範囲比での値）\n")
    p("| 基準点 | 力 F_φφ | 地形 F_φφ | 力 F_cc | 地形 F_cc |")
    p("|---|---|---|---|---|")
    for key, rr in res.items():
        r = rr[("meas+terr", 1.0)]
        Fm, Ft = r["Fs_each"]
        p(f"| {key} | {Fm[0, 0]:.1f} | {Ft[0, 0]:.1f} | {Fm[1, 1]:.1f} | {Ft[1, 1]:.1f} |")
    p("")

    txt = "\n".join(out)
    print(txt)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
    if a.fig and res:
        plot_map(res, a.fig)


def plot_map(res, path):
    """横 c・縦 φ に基準点を置き、φ・c の下限（点推定、絶対値）を書き込む。塗りは φ ≤ 5°（c・φ ともに ○）"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "Noto Sans CJK JP", "font.size": 9,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#9c9c9c", "axes.labelcolor": "#333333",
                         "xtick.color": "#555555", "ytick.color": "#555555"})
    fig, ax = plt.subplots(figsize=(5.4, 4.2), constrained_layout=True)
    ax.add_patch(plt.Rectangle((0, 25), 10, 20, facecolor="#f2f2f2", edgecolor="#bbbbbb", linewidth=1, zorder=0))
    ax.text(0.15, 44.4, "新しい範囲", color="#777777", fontsize=8, va="top")
    for key, rr in res.items():
        c, phi = REFS[key][:2]
        r = rr[("meas+terr", 1.0)]
        ok = t61.both_ok(r)
        fa = conv(r["joint0"][0], 0)[0] if r["pd0"] else math.nan
        ca = conv(r["joint0"][1], 1)[0] if r["pd0"] else math.nan
        f84 = conv(r["q"][2, 0], 0)[0]
        good = ok and fa <= TARGET_PHI_DEG
        col = "#00b894" if good else "#e0475b"
        ax.scatter([c], [phi], s=70, color=col if good else "white", edgecolor=col, linewidth=2, zorder=3)
        ax.annotate(f"{key}\nφ {fa:.1f}°（84%: {f84:.1f}°）\nc {ca:.2f} kPa", (c, phi), xytext=(8, -2), textcoords="offset points",
                    fontsize=8, color="#333333", va="top")
    ax.set_xlim(-0.5, 12.5)
    ax.set_ylim(23, 47)
    ax.set_xlabel("c [kPa]")
    ax.set_ylabel("φ [°]")
    ax.set_title("2つ同時の下限（実機で測れる力＋地形、L = 8.125 m）", fontsize=9, color="#333333")
    ax.text(12.4, 23.4, "塗り：c・φ ○ かつ φ ≤ 5°", ha="right", fontsize=7.5, color="#555555")
    fig.savefig(path, dpi=200)


if __name__ == "__main__":
    main()
