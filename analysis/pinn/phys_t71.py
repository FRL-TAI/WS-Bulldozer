"""
T71：AGX の力の分け方に合わせた物理の項（PyTorch、微分できる）。

置き場所: analysis/pinn/phys_t71.py
決定：notes の decisions/2026-12-14_AGXの力の分け方に合わせた物理の項でPINNを作る.md

  −F̂_x = F_pen(c) + F_sep(φ)                       [kN]
  F_pen (a)：a_pen·c·w·d + b_pen                      （c [kPa]・w・d [m] で c·w·d [kN]。受働土圧の粘着力の部分 2c√K_p の √K_p を定数にまとめた形）
  F_pen (b)：μ_p·w·(½γd²K_p + 2c·d·√K_p)            （Rankine–Bell の受働土圧、K_p = tan²(45° + φ/2)。比べるためだけ）
  F_sep    ：k_sep·[w·γ·d²·N_γ + Q_w·N_Q]·sin(α + δ) （FEE の γ・Q の項。c = 0・c_a = 0）
      den = cos(α + δ) + sin(α + δ)·cot(β + φ')、N_γ = (cot α + cot β)/(2·den)、N_Q = 1/den（fee.py と同じ）
      β（破壊面の水平からの角度）：
        "min"  ：F を最小にする β（fee.py と同じ格子探索、勾配は止める）
        "eq_a" ：Servin ら 2021 の θ(φ', β_s) = 90° − (φ' + β_s)/2、β_s = α（刃の面と前の地面のなす角、≈ 71.6°）
        "eq_b" ：同じ式で β_s = 180° − α（刃の面と後ろの削った地面のなす角、≈ 108.4°）
      φ'：φ、または φ_eff = φ + ψ（ψ = 12.99°、dirt_1 の dilatancyAngle）
  γ = ρ·g（ρ = 1,474 kg/m³）、δ = 22.62°。
"""
import math

import torch

import fee as F

G, RHO, DELTA_DEG = F.G, F.RHO, F.DELTA_DEG
PSI_DIL = 12.988953
RAD = math.pi / 180.0


def t(x):
    return torch.as_tensor(x, dtype=torch.float64)


def pen_a(c_kPa, w, d, a_pen, b_pen):
    return a_pen * c_kPa * w * d + b_pen


def pen_b_shape(c_kPa, phi_deg, w, d):
    """μ_p を掛ける前の受働土圧の形 [kN]"""
    kp = torch.tan((45.0 + phi_deg / 2) * RAD) ** 2
    return w * (0.5 * RHO * G * d ** 2 * kp / 1e3 + 2 * c_kPa * d * torch.sqrt(kp))


def sep_shape(phi_deg, d, alpha_deg, w, Q, beta_mode="eq_b", use_eff=False, delta_deg=DELTA_DEG):
    """k_sep を掛ける前の F_sep [kN]（c = 0 の FEE の −F_x）。引数は放送できるテンソル。解けない点は NaN"""
    phi_deg, d, alpha_deg, w, Q = torch.broadcast_tensors(*(t(x) for x in (phi_deg, d, alpha_deg, w, Q)))
    php = phi_deg + (PSI_DIL if use_eff else 0.0)
    if beta_mode == "min":
        hx, _ = F.fee(d, alpha_deg, torch.zeros_like(d), torch.zeros_like(d), php, w, delta_deg=delta_deg, Q=Q)
        return hx
    bs = alpha_deg if beta_mode == "eq_a" else 180.0 - alpha_deg
    beta = (90.0 - (php + bs) / 2) * RAD
    a = alpha_deg * RAD
    ad = a + delta_deg * RAD
    den = torch.cos(ad) + torch.sin(ad) / torch.tan(beta + php * RAD)
    ng = (1 / torch.tan(a) + 1 / torch.tan(beta)) / (2 * den)
    f = (w * RHO * G * d ** 2 * ng + Q / den) * torch.sin(ad) / 1e3
    ok = (den > 0) & (beta > 0) & (f > 0)
    return torch.where(ok, f, torch.full_like(f, math.nan))


def beta_deg(phi_deg, alpha_deg, beta_mode, use_eff=False):
    php = phi_deg + (PSI_DIL if use_eff else 0.0)
    bs = alpha_deg if beta_mode == "eq_a" else 180.0 - alpha_deg
    return 90.0 - (php + bs) / 2
