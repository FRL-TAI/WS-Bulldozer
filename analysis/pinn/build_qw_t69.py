"""
T69 手順1・2：くさびの上面の荷重 Q_w を 300 本 × 区切り 1〜12 で作り、fee.py の Q の引数を確かめる。

置き場所: analysis/pinn/build_qw_t69.py
使い方（WSL 側の仮想環境。ワークスペース直下で）:
  ~/frl/projects/pinn/.venv/bin/python analysis/pinn/build_qw_t69.py [--out data/pinn/t69]
決定：notes の decisions/2026-12-13_T68の未解決の扱いとQ_wでの学習のし直し.md（決定1・7）

手順（check_fee_t68.py と同じ）：
  - 高さのグリッドから区切りごとの断面 p(ξ) を作る（check_fee_t68.grid_profiles。行のそろえ方・断面の作り方は T68 のまま）。
  - Q_w = (ρ/s)·g·∫_{−d·cot α}^{d·cot β*} p(ξ) dξ。β* は fee_ref.py（真の c・φ、Q = Q_w）で求め直し、3回くり返して合わせる
    （初めの β* は今の Q で求めた値）。
  - Q_w は学習の損失にだけ使う（推論の入力には使わない）。
出力：data/pinn/t69/dataset_qw.npz（episode_name・split・Q_w [N]・L_w [m]・beta_deg、各 (300, 12)。並びは dataset_fee.npz と同じ。
  区切りの軸は dataset_fee.npz の区切り 1〜12）、heightgrid_profiles.npz（300 本の断面）、build_qw_t69.md（確かめの結果）。
確かめ：
  - 学習 240 本の比（記録の −F_x ÷ FEE）の中央値が T68 の 0.745 と ±0.005 以内（fee_ref と、fee.py に Q=Q_w を渡した値の両方）。
  - fee.py の既定の呼び方（Q を渡さない）が、T69 の前の fee.py（git の 10e81d9）と 300 本 × 12 区切りで差 0。
"""
import argparse
import importlib.util
import os
import subprocess
import sys

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "design"))
import check_fee_t68 as T68                      # noqa: E402
import fee as F                                  # noqa: E402

WS = T68.WS
G, RHO, SWELL = T68.G, T68.RHO, T68.SWELL
T68_RATIO = 0.745
OLD_FEE_REV = "10e81d9"


def load_full():
    ds = dict(np.load(os.path.join(WS, "data/pinn/t67/dataset_fee.npz"), allow_pickle=False))
    g = {k: v.numpy() for k, v in F.geom_from_npz(ds).items()}
    fx, fz = (x.numpy() for x in F.forces_from_npz(ds))
    return ds, g, fx, fz


def old_fee_module():
    src = subprocess.run(["git", "show", f"{OLD_FEE_REV}:analysis/pinn/fee.py"], cwd=WS, capture_output=True, text=True,
                         check=True).stdout
    path = os.path.join("/tmp", f"fee_old_{os.getpid()}.py")
    open(path, "w").write(src)
    spec = importlib.util.spec_from_file_location("fee_old", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    os.remove(path)
    return m


def main():
    import argparse as _a
    ap = _a.ArgumentParser()
    ap.add_argument("--out", default="data/pinn/t69")
    a = ap.parse_args()
    out = os.path.join(WS, a.out)
    L = []
    o = L.append
    o("# T69 手順1・2：Q_w の作成と fee.py の Q の引数の確かめ（build_qw_t69.py の出力）\n")
    ds, g, fx, fz = load_full()
    names, split = ds["episode_name"], ds["split"].astype(str)
    c, phi = ds["y"][:, 0], ds["y"][:, 1]
    N = len(names)

    # ---- 手順2：既定の呼び方が変わらない
    old = old_fee_module()
    t = lambda x: torch.as_tensor(x, dtype=torch.float64)    # noqa: E731
    with torch.no_grad():
        hn, vn = F.fee(t(g["d"]), t(g["alpha"]), t(g["V"]), t(c[:, None]), t(phi[:, None]), t(g["w"]))
        ho, vo = old.fee(t(g["d"]), t(g["alpha"]), t(g["V"]), t(c[:, None]), t(phi[:, None]), t(g["w"]))
    dmax = max(float(torch.nan_to_num(hn - ho).abs().max()), float(torch.nan_to_num(vn - vo).abs().max()))
    nan_same = bool((torch.isnan(hn) == torch.isnan(ho)).all())
    o(f"## 手順2：fee.py の既定の呼び方（{N} 本 × 12 区切り、真の c・φ）\n")
    o(f"- T69 の前の fee.py（{OLD_FEE_REV}）との差の最大：{dmax:.3g} kN（−F_x・−F_z）。NaN の位置の一致：{nan_same}。")
    ok_default = dmax == 0.0 and nan_same
    o(f"- 判定：{'差 0（変わらない）' if ok_default else '**差がある（止める条件）**'}\n")

    # ---- 手順1：断面と Q_w
    cache = os.path.join(out, "heightgrid_profiles.npz")
    if os.path.exists(cache):
        z = np.load(cache)
        assert (z["names"] == names).all()
        prof, nsnap = z["prof"], z["nsnap"]
    else:
        prof, nsnap, back = T68.grid_profiles(names)
        np.savez_compressed(cache, prof=prof, nsnap=nsnap, back=back, xi=T68.XI, names=names)
    # T68 の 240 本の断面と同じか（作り方の確かめ）
    z68 = np.load(os.path.join(WS, "data/pinn/t68/heightgrid_profiles.npz"))
    tr = split == "train"
    same68 = np.allclose(np.nan_to_num(prof[tr]), np.nan_to_num(z68["prof"]), rtol=0, atol=1e-12)
    prof, nsnap = prof[:, 1:13], nsnap[:, 1:13]
    o("## 手順1：Q_w（300 本 × 区切り 1〜12）\n")
    o(f"- 高さのグリッドの断面：区切りごとの記録の数 中央値 {np.median(nsnap):.0f}（最小 {nsnap.min()}）。記録のない区切り {(nsnap == 0).sum()}。"
      f"学習 240 本の断面は T68 の heightgrid_profiles.npz と一致：{same68}。")
    acot = g["d"] / np.tan(np.radians(g["alpha"]))
    Q = RHO / SWELL * G * g["V"]
    rf = T68.ref_grid(g, c, phi, Q=Q)
    beta = rf["beta_deg"].copy()
    for it in range(3):
        Qw = RHO / SWELL * G * T68.window_vol(prof, -acot, g["d"] / np.tan(np.radians(beta)))
        rw = T68.ref_grid(g, c, phi, Q=Qw)
        db = np.nanmax(np.abs(rw["beta_deg"] - beta))
        beta = rw["beta_deg"]
    Lw = rw["L"]
    o(f"- β* を3回くり返して合わせた（最後の β* の変化 最大 {db:.3f}°）。")
    bad = ~np.isfinite(Qw) | ~np.isfinite(beta) | (nsnap == 0)
    o(f"- Q_w が NaN・記録なしの区切り：{int(bad.sum())}"
      + ("" if not bad.any() else "（" + "、".join(f"{s} {int(bad[split == s].sum())}" for s in ("train", "val", "test")) + "）"))
    for s in ("train", "val", "test"):
        m = split == s
        o(f"  - {s}（{m.sum()} 本）：Q_w ÷ 今の Q 中央値 {np.nanmedian(Qw[m] / Q[m]):.3f}、Q_w 中央値 {np.nanmedian(Qw[m]) / 1e3:.2f} kN、"
          f"L_w 中央値 {np.nanmedian(Lw[m]):.3f} m、β* 中央値 {np.nanmedian(beta[m]):.2f}°")
    # 比
    with torch.no_grad():
        hq, _ = F.fee(t(g["d"]), t(g["alpha"]), t(g["V"]), t(c[:, None]), t(phi[:, None]), t(g["w"]), Q=t(Qw))
    hq = hq.numpy()
    r_ref = np.nanmedian(fx[tr] / (rw["mFx"][tr] / 1e3))
    r_py = np.nanmedian(fx[tr] / hq[tr])
    o(f"- 学習 240 本の比（記録の −F_x ÷ FEE）の中央値：fee_ref {r_ref:.4f}、fee.py（Q=Q_w） {r_py:.4f}（T68 {T68_RATIO}）。"
      f"全 300 本 {np.nanmedian(fx / hq):.4f}。")
    ok_ratio = abs(r_ref - T68_RATIO) <= 0.005 and abs(r_py - T68_RATIO) <= 0.005
    o(f"- fee.py と fee_ref の差（Q=Q_w、−F_x）：相対差の最大 {np.nanmax(np.abs(hq / (rw['mFx'] / 1e3) - 1)):.2e}、中央値 {np.nanmedian(np.abs(hq / (rw['mFx'] / 1e3) - 1)):.2e}。")
    o(f"- 判定：比 {'0.745 ± 0.005 に入る' if ok_ratio else '**0.745 ± 0.005 に入らない（止める条件）**'}、"
      f"NaN {'なし' if not bad.any() else '**あり（止める条件）**'}。")
    np.savez(os.path.join(out, "dataset_qw.npz"), episode_name=names, split=ds["split"], Q_w=Qw, L_w=Lw, beta_deg=beta,
             bins=np.arange(1, 13), Q_vis=Q, fee_x_qw=hq)
    open(os.path.join(out, "build_qw_t69.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    return 0 if (ok_default and ok_ratio and not bad.any()) else 2


if __name__ == "__main__":
    sys.exit(main())
