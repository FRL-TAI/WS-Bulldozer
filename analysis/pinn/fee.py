"""
T67：微分できる FEE（McKyes の式に上載荷重 Q を足したもの）。PyTorch。

置き場所: analysis/pinn/fee.py
決定：notes の decisions/2026-12-13_PINNの損失の形と第一版の比較.md

式（付着力 c_a = 0、地表の傾き 0）：
    den  = cos(α + δ) + sin(α + δ)·cot(β + φ)
    N_γ  = (cot α + cot β) / (2·den)
    N_c  = (1 + cot β·cot(β + φ)) / den
    N_Q  = 1 / den
    F    = w·(γ·d²·N_γ + c·d·N_c) + Q·N_Q          [N]（刃の面に、面の法線から δ 傾いて働く土の反力）
    −F_x = F·sin(α + δ)                              （進行方向と逆向きを正）
    −F_z = vsign·F·cos(α + δ)                        （下向きを正。McKyes の向きは vsign = +1）
  - 鉛直の向き：McKyes では刃が受ける鉛直の力は F·cos(α + δ) で下向き（α + δ < 90° で刃が引き込まれ、> 90° で押し上げられる）。
    関門5（check_physics.py）は α = 180° − blade_alpha_deg とし、鉛直を −F·cos(α + δ) としていた（vsign = −1）。T67 の check_fee_t67.py で両方を比べる。
  - γ = ρ·g（地山の密度。くさびは地山の土）。Q = (ρ/s)·g·V（V は `pile_volume_vis` の区切りの平均。山は緩んだ土）。
  - N_Q = 1/den は、くさびの上に載った鉛直の荷重 Q（全量 [N]）がくさびの重さと同じ形で効くことから来る。
    McKyes の q·d·N_q·w（q は上載の圧力、N_q = (cot α + cot β)/den）で、q·w·d·(cot α + cot β) = Q と置いたものと同じ。
  - β（破壊面の角度）は、区切りごとに F を最小にする値を格子（BETA_GRID）で探し、勾配を止める（c・φ への勾配は β* での F から取る）。
  - α は FEE の刃の角度（刃の面と、刃の前の地面とのなす角。鉛直で 90°）。記録の `blade_alpha_deg` からの換算は ALPHA_CONV。

定数の出典：
  - δ = 22.62°（排土板と土の接触材料の摩擦係数 0.4167、atan 0.4167）。notes の docs/phase1.md §3（表と 3.1）、
    decisions/2026-11-17_δは同定対象外として固定する.md。
  - ρ = 1,474 kg/m³・s = 1.28（dirt_1。docs/phase1.md §3 の表、data/pinn/t66/DATASET.md）。
"""
import math

import torch

G = 9.81
DELTA_DEG = 22.62
RHO = 1474.0
SWELL = 1.28
BETA_GRID = torch.arange(1.0, 89.01, 0.25, dtype=torch.float64)   # [deg]

# 記録の blade_alpha_deg（刃先→上端のベクトルと後ろ向きの水平のなす角、70〜74°。上端が刃先より後ろ）→ FEE の α
#   McKyes の α は、くさびの上面の長さが d·(cot α + cot β) になる角度（後ろに傾いた刃で 90° 未満）なので、"a" が幾何に合う。
ALPHA_CONV = {
    "a": lambda a: a,                # McKyes の幾何に合う換算（α ≈ 71.6°）
    "180-a": lambda a: 180.0 - a,    # 関門5（analysis/validation/check_physics.py）の換算（α ≈ 108.4°。上端が前に傾いた刃の幾何になる）
}
ALPHA_CONV_USED = "a"


def fee(d, alpha_deg, V, c, phi_deg, w, delta_deg=DELTA_DEG, rho=RHO, s=SWELL, vsign=1.0, terms=False, Q=None):
    """FEE の (−F_x, −F_z) [kN]。引数は互いに放送できるテンソル（c [Pa]、φ [deg]、d [m]、V [m³]、w [m]、α [deg]）。

    Q：上載荷重 [N] を外から渡すとき（T69 の Q_w など。V と放送できる形）。None（既定）なら今までどおり (ρ/s)·g·V。

    terms=True のときは、成分ごとの内訳（F の γ・c・Q の項 [kN] と β* [deg]）を dict で一緒に返す。
    """
    d, alpha_deg, V, c, phi_deg, w = torch.broadcast_tensors(*(torch.as_tensor(x, dtype=torch.float64)
                                                               for x in (d, alpha_deg, V, c, phi_deg, w)))
    rad = math.pi / 180.0
    a = alpha_deg * rad
    ad = a + delta_deg * rad
    ph = phi_deg * rad
    gamma = rho * G
    Q = rho / s * G * V if Q is None else torch.broadcast_to(torch.as_tensor(Q, dtype=torch.float64), V.shape)

    def parts(b, x):
        """x = (a, ad, ph, d, w, c, Q)。b と放送できる形で渡す"""
        a_, ad_, ph_, d_, w_, c_, Q_ = x
        den = torch.cos(ad_) + torch.sin(ad_) / torch.tan(b + ph_)
        cot_a, cot_b = 1.0 / torch.tan(a_), 1.0 / torch.tan(b)
        fg = w_ * gamma * d_ ** 2 * (cot_a + cot_b) / (2 * den)
        fc = w_ * c_ * d_ * (1 + cot_b / torch.tan(b + ph_)) / den
        fq = Q_ / den
        return den, fg, fc, fq

    x = (a, ad, ph, d, w, c, Q)
    with torch.no_grad():                          # β の格子探索（勾配を止める）
        bg = BETA_GRID.to(d.device) * rad
        den, fg, fc, fq = parts(bg, tuple(v.detach().unsqueeze(-1) for v in x))
        f = fg + fc + fq
        ok = (den > 0) & (f > 0)
        f = torch.where(ok, f, torch.full_like(f, math.inf))
        beta = bg[f.argmin(-1)]
        found = torch.isfinite(f.min(-1).values)
    den, fg, fc, fq = parts(beta.detach(), x)
    F = fg + fc + fq
    nan = torch.full_like(F, math.nan)
    F = torch.where(found, F, nan)
    hx = F * torch.sin(ad) / 1e3
    vz = vsign * F * torch.cos(ad) / 1e3
    if terms:
        return hx, vz, dict(F_gamma=fg / 1e3, F_c=fc / 1e3, F_Q=fq / 1e3, F=F / 1e3, beta_deg=beta / rad)
    return hx, vz


def geom_from_npz(ds, bins=slice(1, 13), conv=ALPHA_CONV_USED):
    """dataset_fee.npz から、区切り 1〜12 の FEE の幾何量（d・α・V・w）をテンソルで返す（各 (N, 12)）"""
    seq_cols = [str(x) for x in ds["seq_cols"]]
    fee_cols = [str(x) for x in ds["fee_cols"]]
    S, FS = ds["seq"][:, bins, :], ds["fee_seq"][:, bins, :]
    t = lambda x: torch.as_tensor(x, dtype=torch.float64)    # noqa: E731
    return dict(d=t(S[..., seq_cols.index("depth")]),
                alpha=t(ALPHA_CONV[conv](FS[..., fee_cols.index("blade_alpha_deg")])),
                V=t(FS[..., fee_cols.index("pile_volume_vis")]),
                w=t(FS[..., fee_cols.index("blade_width")]))


def forces_from_npz(ds, bins=slice(1, 13)):
    """記録の (−F_x, −F_z) [kN]、各 (N, 12)"""
    seq_cols = [str(x) for x in ds["seq_cols"]]
    S = ds["seq"][:, bins, :]
    return (torch.as_tensor(S[..., seq_cols.index("Fx")], dtype=torch.float64),
            torch.as_tensor(S[..., seq_cols.index("Fz")], dtype=torch.float64))
