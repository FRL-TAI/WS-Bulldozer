"""
T68：FEE の独立な参照実装（NumPy・SciPy）。fee.py を写さず、くさびの力のつり合いを直接解く。

置き場所: analysis/pinn/fee_ref.py
決定：notes の decisions/2026-12-13_T67の未解決の扱いとFEEの実装の検証.md

幾何（2 次元、x：前方、z：上方、刃先が原点。McKyes の幾何）：
  - 刃の面：刃先から上端への向き t_b = (−cos α, sin α)。α は刃の面と水平のなす角（上端が刃先より後ろで α < 90°）。
    記録の `blade_alpha_deg`（刃先→上端のベクトルと後ろ向きの水平のなす角）がそのまま α になる。
  - 破壊面：刃先から前上方への向き t_f = (cos β, sin β)。地表（z = d）に x = d·cot β で出る。
  - くさび：刃の面・破壊面・地表で囲む三角形。上面の長さ L = d·(cot α + cot β)、重さ W = γ·w·d²·L/(2d)。
  - 刃がくさびを押す力：刃の面の法線 n_b = (sin α, cos α)（土の側）の N と、摩擦 tan δ·N。
    土は刃の面を上へ滑る（刃に対するくさびの相対速度の t_b 成分 = V·sin β / sin(α + β) > 0）ので、
    摩擦は土に対して下向き（−t_b）。合力 P = N / cos δ は法線から δ 傾く。
  - 破壊面の下の地山がくさびを押す力：法線 n_f = (−sin β, cos β)（くさびの側）の R と、摩擦 tan φ·R（−t_f）、
    粘着力 c·w·d / sin β（−t_f）。くさびは破壊面を上へ滑る。
  - 上載荷重：鉛直下向き。全量 Q [N] を固定で与えるか、上載圧 q [Pa] で q·w·L（β とともに変わる）を与える。
  - 未知数 N・R の 2 元 1 次方程式を解き、P を β について有界の 1 次元最小化（scipy の minimize_scalar）で最小にする。
排土板が土から受ける力（記録の F_total と同じ向き）は −P·(sin(α + δ), cos(α + δ)) なので、
  −F_x = P·sin(α + δ)、−F_z = P·cos(α + δ)（下向きを正）。
角度は入口で度からラジアンに換算し、中ではすべてラジアンで扱う。c は Pa、力は N（_kN の付く値は kN）。
"""
import math

import numpy as np
from scipy.optimize import minimize_scalar

G = 9.81


def _P(beta, a, dl, ph, d, w, gamma, c, Q, q):
    """β [rad] でのつり合いから、刃の合力 P [N] と内訳を返す（解けないときは P = nan）"""
    L = d * (1 / math.tan(a) + 1 / math.tan(beta))
    W = 0.5 * gamma * w * d * L
    S = Q + q * w * L
    C = c * w * d / math.sin(beta)
    nb = np.array([math.sin(a), math.cos(a)])
    tb = np.array([-math.cos(a), math.sin(a)])
    nf = np.array([-math.sin(beta), math.cos(beta)])
    tf = np.array([math.cos(beta), math.sin(beta)])
    eb = nb - math.tan(dl) * tb            # 刃がくさびを押す力の向き（N あたり）
    ef = nf - math.tan(ph) * tf            # 地山がくさびを押す力の向き（R あたり）
    rhs = -(np.array([0.0, -(W + S)]) - C * tf)
    A = np.c_[eb, ef]
    if abs(np.linalg.det(A)) < 1e-12:
        return math.nan, None
    N, R = np.linalg.solve(A, rhs)
    if N <= 0 or R <= 0:
        return math.nan, None
    P = N / math.cos(dl)
    return P, dict(W=W, S=S, C=C, N=N, R=R, L=L)


def fee_ref(d, alpha_deg, c, phi_deg, w, gamma, delta_deg, Q=0.0, q=0.0, beta_deg=None, split=True):
    """1 点の FEE。β を最小化（beta_deg を与えたときはその β で評価）。

    返す dict：P・mFx・mFz [N]、beta_deg、L（くさびの上面の長さ）[m]、
    split=True のときは P の項ごとの内訳 P_gamma・P_c・P_Q（同じ β で、ほかの荷重を 0 にして解いた値。式が線形なので和が P）。
    """
    rad = math.pi / 180
    a, dl, ph = alpha_deg * rad, delta_deg * rad, phi_deg * rad
    args = (a, dl, ph, d, w, gamma, c, Q, q)
    if beta_deg is None:
        hi = min(math.pi / 2, math.pi - a - dl - ph) - 1e-6     # den > 0（α + δ + β + φ < 180°）
        lo = 1e-4
        if hi <= lo:
            return dict(P=math.nan, mFx=math.nan, mFz=math.nan, beta_deg=math.nan, L=math.nan)

        def f(b):
            p, _ = _P(b, *args)
            return p if np.isfinite(p) else 1e30

        # 粗い格子で谷を囲んでから有界の最小化（谷が1つでない場合に備える）
        bs = np.linspace(lo, hi, 181)
        fs = np.array([f(b) for b in bs])
        k = int(np.argmin(fs))
        r = minimize_scalar(f, bounds=(bs[max(k - 1, 0)], bs[min(k + 1, len(bs) - 1)]), method="bounded",
                            options=dict(xatol=1e-10))
        beta = r.x
    else:
        beta = beta_deg * rad
    P, info = _P(beta, *args)
    out = dict(P=P, mFx=P * math.sin(a + dl), mFz=P * math.cos(a + dl), beta_deg=beta / rad,
               L=d * (1 / math.tan(a) + 1 / math.tan(beta)))
    if split and np.isfinite(P):
        out["P_gamma"] = _P(beta, a, dl, ph, d, w, gamma, 0.0, 0.0, 0.0)[0] if gamma > 0 else 0.0
        out["P_c"] = _P(beta, a, dl, ph, d, w, 0.0, c, 0.0, 0.0)[0] if c > 0 else 0.0
        out["P_Q"] = (_P(beta, a, dl, ph, d, w, 0.0, 0.0, Q, q)[0] if (Q > 0 or q > 0) else 0.0)
    return out


# ---- 解析解 ----
def rankine_kp(phi_deg):
    return math.tan(math.radians(45 + phi_deg / 2)) ** 2


def coulomb_kp(phi_deg, delta_deg):
    """鉛直な壁・水平な地表のクーロンの受働土圧係数（合力 P = Kp·γ·d²/2 は壁の法線から δ 傾く）"""
    p, dl = math.radians(phi_deg), math.radians(delta_deg)
    return math.cos(p) ** 2 / (math.cos(dl) * (1 - math.sqrt(math.sin(p + dl) * math.sin(p) / math.cos(dl))) ** 2)
