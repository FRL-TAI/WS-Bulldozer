"""
T67 手順2：FEE の当てはまりの確認（学習 240 本、区切り 1〜12）。

置き場所: analysis/pinn/check_fee_t67.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/check_fee_t67.py [--ds data/pinn/t67/dataset_fee.npz] [--out data/pinn/t67]

決定：notes の decisions/2026-12-13_PINNの損失の形と第一版の比較.md
まず止める条件（NEXT.md の T67）を確かめる：
  (a) 刃の角度の換算と鉛直の向きの取り方ごとに、FEE の −F_z/−F_x の符号・大きさを記録と比べる。
  (b) 比（記録 ÷ FEE）の中央値が 0.1〜10 に入るか。
どの取り方も止める条件に当たるときは、比べた数字を check_fee_t67.md に書いて終わる（学習に進まない）。
当たらない取り方があれば、その取り方で比の分布・決定係数・向きの比・区切りと c・φ に対する傾向・共通の補正・Q の項の割合を出す。
"""
import argparse
import math
import os
import sys

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fee as F                                  # noqa: E402

WS = os.path.abspath(os.path.join(HERE, "..", ".."))
# (名前, α の換算, 鉛直の向き, 説明)
VARIANTS = [
    ("A", "a", +1.0, "α = blade_alpha_deg（≈71.6°）、McKyes の向き（下向き = F·cos(α+δ)）"),
    ("B", "180-a", +1.0, "α = 180° − blade_alpha_deg（≈108.4°）、McKyes の向き"),
    ("C", "180-a", -1.0, "α = 180° − blade_alpha_deg、関門5 の向き（下向き = −F·cos(α+δ)）"),
    ("D", "a", -1.0, "α = blade_alpha_deg、関門5 の向き（参考：幾何と向きの組が食い違う）"),
]


def r2(y, f):
    m = np.isfinite(y) & np.isfinite(f)
    y, f = y[m], f[m]
    return 1 - ((y - f) ** 2).sum() / ((y - y.mean()) ** 2).sum()


def q(x, ps=(5, 25, 50, 75, 95)):
    x = x[np.isfinite(x)]
    return " / ".join(f"{v:.3g}" for v in np.percentile(x, ps)) if len(x) else "—"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ds", default="data/pinn/t67/dataset_fee.npz")
    ap.add_argument("--out", default="data/pinn/t67")
    a = ap.parse_args()
    ds = dict(np.load(os.path.join(WS, a.ds)))
    tr = ds["split"] == "train"
    fx, fz = (x.numpy()[tr] for x in F.forces_from_npz(ds))
    c = torch.as_tensor(ds["y"][tr, 0:1])
    ph = torch.as_tensor(ds["y"][tr, 1:2])
    phi = ds["y"][tr, 1]
    rec_dir = fz / fx
    lines = []
    out = lines.append
    out("# T67 手順2：FEE の当てはまり（止める条件の確かめ）\n")
    out(f"- データ：`{a.ds}` の学習 {tr.sum()} 本 × 区切り 1〜12（{tr.sum() * 12} 区切り）。真の (c, φ) を与える。")
    out(f"- 定数：δ = {F.DELTA_DEG}°（docs/phase1.md §3、摩擦係数 0.4167）、c_a = 0、地表の傾き 0、ρ = {F.RHO:.0f} kg/m³、s = {F.SWELL}、"
        f"γ = ρg、Q = (ρ/s)·g·V（V = `pile_volume_vis` の区切りの平均）、β は {float(F.BETA_GRID[0]):.0f}〜{float(F.BETA_GRID[-1]):.0f}° を "
        f"{float(F.BETA_GRID[1] - F.BETA_GRID[0])}° おきに探す。")
    out(f"- 記録の −F_z/−F_x（下向きを正）：中央値 {np.median(rec_dir):.3f}、5〜95% {q(rec_dir, (5, 95))}、正の割合 {np.mean(rec_dir > 0):.3f}。"
        f"記録の −F_x の中央値 {np.median(fx):.2f} kN、−F_z {np.median(fz):.2f} kN。\n")
    out("## 換算と向きの取り方ごとの比べ\n")
    out("| 取り方 | 中身 | FEE が解ける区切り | FEE の −F_z/−F_x（中央値） | 符号が記録と同じ割合 | 記録 ÷ FEE（−F_x、中央値） | 記録 ÷ FEE（−F_z、中央値） | β*（中央値） | Q の項の割合（中央値） | 止める条件 |")
    out("|---|---|---|---|---|---|---|---|---|---|")
    res = {}
    for name, conv, vs, desc in VARIANTS:
        g = F.geom_from_npz({k: v[tr] if isinstance(v, np.ndarray) and v.shape[:1] == (len(tr),) else v for k, v in ds.items()},
                            conv=conv)
        hx, vz, t = F.fee(g["d"], g["alpha"], g["V"], c, ph, g["w"], vsign=vs, terms=True)
        hx, vz = hx.numpy(), vz.numpy()
        ok = np.isfinite(hx)
        d = vz / hx
        same = np.mean(np.sign(d[ok]) == np.sign(rec_dir[ok]))
        rx, rz = np.median(fx[ok] / hx[ok]), np.median(fz[ok] / vz[ok])
        qs = np.median((t["F_Q"] / t["F"]).numpy()[ok])
        stop = []
        if same < 0.5:
            stop.append("符号が逆")
        for nm, r in (("−F_x", rx), ("−F_z", rz)):
            if not 0.1 <= r <= 10:
                stop.append(f"比 {nm} {r:.3g}")
        if ok.mean() < 1:
            stop.append(f"解けない区切り {(~ok).sum()}")
        res[name] = dict(ok=ok, hx=hx, vz=vz, t=t, stop=stop, conv=conv, vs=vs)
        out(f"| {name} | {desc} | {ok.sum()} / {ok.size} | {np.median(d[ok]):+.3f} | {same:.3f} | {rx:.3g} | {rz:.3g} | "
            f"{np.median(t['beta_deg'].numpy()[ok]):.1f}° | {qs:.2f} | {'；'.join(stop) or 'なし'} |")

    # B・C の φ による違い（解けない区切りと比の φ 依存）
    out("\n## α = 180° − blade_alpha_deg（B・C）の φ ごとの値\n")
    out("FEE が解けるには α + δ + β + φ < 180° が要る（den > 0）。α + δ ≈ 131° なので β + φ < 約 49° になり、φ が大きいと β がほぼ 0 の細長いくさびになる。\n")
    out("| φ [°] | 区切りの数 | 解けない区切り | β*（中央値） | 記録 ÷ FEE（−F_x、中央値） | Q の項の割合 |")
    out("|---|---|---|---|---|---|")
    rb = res["B"]
    for lo, hi in ((25, 30), (30, 35), (35, 40), (40, 45), (45, 50.01)):
        m = np.repeat(((phi >= lo) & (phi < hi))[:, None], 12, 1)
        ok = m & rb["ok"]
        out(f"| {lo}〜{min(hi, 50):.0f} | {m.sum()} | {(m & ~rb['ok']).sum()} | {np.median(rb['t']['beta_deg'].numpy()[ok]):.1f}° | "
            f"{np.median(fx[ok] / rb['hx'][ok]):.3g} | {np.median((rb['t']['F_Q'] / rb['t']['F']).numpy()[ok]):.2f} |")

    # A の δ への感度（向きだけ。δ は決定で固定なので参考）
    out("\n## 参考：α = blade_alpha_deg（McKyes の向き）で δ を変えたときの FEE の −F_z/−F_x\n")
    out("FEE の向きは α + δ だけで決まり（−F_z/−F_x = cot(α + δ)）、c・φ・Q によらない。\n")
    am = float(np.median(F.ALPHA_CONV["a"](ds["fee_seq"][tr, 1:13, 1])))
    for dl in (F.DELTA_DEG, 10.0, 0.0, -10.0):
        out(f"- δ = {dl:+.2f}°：cot(α + δ) = {1 / math.tan(math.radians(am + dl)):+.3f}（α の中央値 {am:.1f}°）")
    need = 90 - math.degrees(math.atan(np.median(rec_dir))) - am
    out(f"- 記録の中央値 {np.median(rec_dir):.3f} に合う δ：{need:+.1f}°（土が刃の面を下向きに滑る向きの摩擦になる）")

    ok_any = [n for n in ("A", "B", "C") if not res[n]["stop"]]
    out("\n## 判定\n")
    if not ok_any:
        out("- 幾何に合う取り方（A・B・C）のすべてが止める条件に当たった。学習に進まない。")
    else:
        out(f"- 止める条件に当たらない取り方：{', '.join(ok_any)}")
    os.makedirs(os.path.join(WS, a.out), exist_ok=True)
    md = "\n".join(lines) + "\n"
    open(os.path.join(WS, a.out, "check_fee_t67.md"), "w").write(md)
    print(md)
    return 0 if ok_any else 2


if __name__ == "__main__":
    sys.exit(main())
