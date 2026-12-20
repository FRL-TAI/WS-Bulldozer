"""T83b7：/sim/earthmoving_truth（7 個）を /sim/debug/soil_truth（72 個）・blade_state と sim_time で突き合わせる。

notes decisions/2026-12-20_soil_truthを推定器に効きそうなマクロな量だけにしearthmoving_truthとする.md

使い方（コンテナ内）:
  # 1. 記録（test_episode・collect_data の裏で動かす。実時間で --duration 秒、または Ctrl-C で終わる）
  python3 analysis/validation/check_earthmoving_truth.py record --out <csv> --duration 300
  # 2. 集計（記録した csv と、同じ実行の ep*.csv を合わせる）
  python3 analysis/validation/check_earthmoving_truth.py summary --rec <csv> --ep <ep*.csv> [--out <summary.md>]

record の列：
  sim_time, phase（episode_status の最新値）,
  wedge_mass, front_flow_mass, inner_fill_ratio, pile_static_mass, pile_flow_mass, cut_volume_step（earthmoving_truth）,
  front_soil_mass, front_dynamic_mass, front_dead_load_fraction, pile_mass_particle, excavated_volume_step,
  pile_vol_terrain, pile_bulk_density（debug/soil_truth の同じ sim_time の値）
  3 つのトピックがそろった sim_time だけを書く。そろわなかった sim_time の数は終わりに出す。

summary で見ること：
  - 照合：wedge_mass = front_soil_mass、front_flow_mass = front_dynamic_mass、inner_fill_ratio = front_dead_load_fraction、
          pile_flow_mass = pile_mass_particle、cut_volume_step = excavated_volume_step（差 0。両方 NaN も一致とする）
  - pile_static_mass：pile_vol_terrain が 0 の行で 0 か。正の行の pile_static_mass ÷ pile_vol_terrain（範囲の平均の ρ·K）の分布を、
          ρ（label_rho0）・ρ/s と並べ、ρ × (0.8〜1.3) の外の割合を出す
  - cut_volume_step：0 の行の割合、値の分布。running の足し上げと、Σ depth × blade_width × Δdistance（running、depth > 0）の比
"""
import argparse
import csv
import json
import math
import sys
import time

EARTH = ("wedge_mass", "front_flow_mass", "inner_fill_ratio", "pile_static_mass", "pile_flow_mass", "cut_volume_step")
PAIRS = (("wedge_mass", "front_soil_mass"), ("front_flow_mass", "front_dynamic_mass"),
         ("inner_fill_ratio", "front_dead_load_fraction"), ("pile_flow_mass", "pile_mass_particle"),
         ("cut_volume_step", "excavated_volume_step"))
OLD = tuple(o for _, o in PAIRS) + ("pile_vol_terrain", "pile_bulk_density", "pile_static_mass_k")
TOPIC_EARTH = "/sim/earthmoving_truth"
TOPIC_DEBUG = "/sim/debug/soil_truth"
TOPIC_BLADE = "/d37pxi_24/blade_state"


def by_name(msg):
    names = msg.layout.dim[0].label.split(",") if msg.layout.dim else []
    return dict(zip(names, msg.data))


def record(a):
    import rclpy
    from rclpy.node import Node
    from std_msgs.msg import Float64MultiArray, String

    class Rec(Node):
        def __init__(self):
            super().__init__("check_earthmoving_truth")
            self.f = open(a.out, "w", newline="")
            self.w = csv.writer(self.f)
            self.w.writerow(("sim_time", "phase") + EARTH + OLD)
            self.phase = ""
            self.buf = {}           # sim_time → {"e": dict, "s": dict, "b": True}
            self.rows = 0
            self.incomplete = 0
            self.create_subscription(Float64MultiArray, TOPIC_EARTH, lambda m: self.put("e", m), 100)
            self.create_subscription(Float64MultiArray, TOPIC_DEBUG, lambda m: self.put("s", m), 100)
            self.create_subscription(Float64MultiArray, TOPIC_BLADE, lambda m: self.put("b", m), 100)
            self.create_subscription(String, "/sim/episode_status", self.on_status, 10)

        def on_status(self, m):
            try:
                self.phase = json.loads(m.data).get("phase", "")
            except json.JSONDecodeError:
                pass

        def put(self, key, m):
            d = by_name(m)
            t = d.get("sim_time")
            if t is None:
                return
            e = self.buf.setdefault(t, {})
            e[key] = d
            if len(e) == 3:
                del self.buf[t]
                self.w.writerow([f"{t:.6f}", self.phase] + [e["e"].get(n, math.nan) for n in EARTH]
                                + [e["s"].get(n, math.nan) for n in OLD])
                self.rows += 1
            # 1 s（シミュレーション時刻）より古い組は、そろわなかったものとして捨てる
            for k in [k for k in self.buf if k < t - 1.0]:
                del self.buf[k]
                self.incomplete += 1

    rclpy.init()
    n = Rec()
    try:
        t_end = time.time() + a.duration
        while time.time() < t_end:
            rclpy.spin_once(n, timeout_sec=0.05)
    except KeyboardInterrupt:
        pass
    finally:
        n.incomplete += len(n.buf)
        n.f.close()
        print(f"書いた行 {n.rows}、3 つがそろわなかった sim_time {n.incomplete}")
        try:
            rclpy.shutdown()
        except Exception:
            pass


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def quantiles(v, qs=(0.0, 0.05, 0.25, 0.5, 0.75, 0.95, 1.0)):
    v = sorted(v)
    if not v:
        return [math.nan] * len(qs)
    return [v[min(len(v) - 1, max(0, int(round(q * (len(v) - 1)))))] for q in qs]


def summary(a):
    rec = read_csv(a.rec)
    ep = read_csv(a.ep)
    out = []
    p = out.append
    p(f"# earthmoving_truth の確かめ\n\n- 記録：`{a.rec}`（{len(rec)} 行）\n- エピソード：`{a.ep}`（{len(ep)} 行）\n")

    # ---- 照合 ----
    p("## 照合（earthmoving_truth と debug/soil_truth の旧名の値）\n")
    p("| 新しい名前 | 旧名 | 一致 | 不一致 | 差の絶対値の最大 |\n|---|---|---|---|---|")
    all_ok = True
    for new, old in PAIRS:
        ok = bad = 0
        dmax = 0.0
        for r in rec:
            x, y = fnum(r[new]), fnum(r[old])
            if (math.isnan(x) and math.isnan(y)) or x == y:
                ok += 1
            else:
                bad += 1
                if not (math.isnan(x) or math.isnan(y)):
                    dmax = max(dmax, abs(x - y))
        all_ok &= bad == 0
        p(f"| `{new}` | `{old}` | {ok} | {bad} | {dmax:.3g} |")
    p(f"\n照合：{'すべて一致' if all_ok else '不一致あり'}\n")

    # ---- pile_static_mass ----
    rho = fnum(ep[0].get("label_rho0")) if ep else math.nan
    s = fnum(ep[0].get("label_swell")) if ep else math.nan
    zero_rows = [r for r in rec if fnum(r["pile_vol_terrain"]) == 0.0]
    zero_bad = sum(1 for r in zero_rows if fnum(r["pile_static_mass"]) != 0.0)
    pos = [r for r in rec if fnum(r["pile_vol_terrain"]) > 0.0 and not math.isnan(fnum(r["pile_static_mass"]))]
    ratio = [fnum(r["pile_static_mass"]) / fnum(r["pile_vol_terrain"]) for r in pos]
    out_band = sum(1 for x in ratio if not (0.8 * rho <= x <= 1.3 * rho))
    p("## pile_static_mass\n")
    p(f"- ρ（label_rho0）{rho:.1f} kg/m³、s {s:.3f}、ρ/s {rho / s:.1f} kg/m³")
    p(f"- pile_vol_terrain が 0 の行：{len(zero_rows)} 行、そのうち pile_static_mass が 0 でない行 {zero_bad}")
    p(f"- pile_vol_terrain が正の行：{len(pos)} 行")
    if ratio:
        q = quantiles(ratio)
        p("- pile_static_mass ÷ pile_vol_terrain [kg/m³]（最小・5%・25%・中央値・75%・95%・最大）："
          + "・".join(f"{x:.1f}" for x in q))
        p(f"- 同じ比 ÷ ρ（＝ 範囲の平均の K）の中央値 {q[3] / rho:.3f}、ρ × (0.8〜1.3) の外の行 {out_band}（{out_band / len(ratio):.1%}）")
        # pile_vol_terrain の大きい行（山が地形として残っている行）での比
        for ph in ("running", "raising"):
            rp = [fnum(r["pile_static_mass"]) / fnum(r["pile_vol_terrain"]) for r in pos if r["phase"] == ph]
            if rp:
                q2 = quantiles(rp)
                p(f"- {ph} の行（{len(rp)} 行）の比（最小・5%・25%・中央値・75%・95%・最大）：" + "・".join(f"{x:.1f}" for x in q2)
                  + f"、ρ × (0.8〜1.3) の外 {sum(1 for x in rp if not (0.8 * rho <= x <= 1.3 * rho))} 行")
        big = sorted(pos, key=lambda r: -fnum(r["pile_vol_terrain"]))[:max(1, len(pos) // 10)]
        rb = [fnum(r["pile_static_mass"]) / fnum(r["pile_vol_terrain"]) for r in big]
        p(f"- pile_vol_terrain の上位 10% の行（{len(big)} 行、{fnum(big[-1]['pile_vol_terrain']):.4f} m³ 以上）の比の中央値 {quantiles(rb)[3]:.1f} kg/m³")
    # 段3'（T83b7）：getMass の柱ごとの増分（pile_static_mass）と、前の式（pile_static_mass_k、debug の末尾）
    if rec and "pile_static_mass_k" in rec[0]:
        p("\n### 柱ごとの増分（pile_static_mass）と前の式（pile_static_mass_k）\n")
        both = [r for r in rec if not math.isnan(fnum(r["pile_static_mass"])) and not math.isnan(fnum(r["pile_static_mass_k"]))]
        for ph in ("running", "raising", "done"):
            rs = [r for r in both if r["phase"] == ph]
            if not rs:
                continue
            d = [fnum(r["pile_static_mass"]) - fnum(r["pile_static_mass_k"]) for r in rs]
            q = quantiles(d)
            p(f"- {ph}（{len(rs)} 行）：新 − 前 [kg]（最小・5%・25%・中央値・75%・95%・最大）：" + "・".join(f"{x:.1f}" for x in q))
        nz0 = [fnum(r["pile_static_mass"]) for r in zero_rows]
        p(f"- pile_vol_terrain が 0 の行（{len(nz0)} 行）での pile_static_mass：0 の行 {sum(1 for x in nz0 if x == 0.0)}、"
          f"最大 {max(nz0) if nz0 else math.nan:.2f} kg")
        run_pos = [r for r in pos if r["phase"] == "running"]
        if run_pos:
            top = max(run_pos, key=lambda r: fnum(r["pile_vol_terrain"]))
            est = fnum(top["pile_vol_terrain"]) * rho / s
            p(f"- running で pile_vol_terrain が最大の行（sim_time {fnum(top['sim_time']):.2f}）：pile_vol_terrain {fnum(top['pile_vol_terrain']):.3f} m³、"
              f"見積もり（× ρ/s）{est:.1f} kg、pile_static_mass {fnum(top['pile_static_mass']):.1f} kg（比 {fnum(top['pile_static_mass']) / est:.3f}）、"
              f"pile_static_mass_k {fnum(top['pile_static_mass_k']):.1f} kg")
            mx = max(fnum(r["pile_static_mass"]) for r in run_pos)
            mv = max(fnum(r["pile_vol_terrain"]) for r in run_pos)
            p(f"- running の pile_static_mass の最大 {mx:.1f} kg ÷（pile_vol_terrain の最大 {mv:.3f} m³ × ρ/s ＝ {mv * rho / s:.1f} kg）＝ {mx / (mv * rho / s):.3f}")
    by_phase = {}
    for r in rec:
        by_phase.setdefault(r["phase"], []).append(r)
    p("\n| phase | 行 | pile_vol_terrain の最大 [m³] | pile_static_mass の最大 [kg] | pile_flow_mass の最大 [kg] |\n|---|---|---|---|---|")
    for ph, rs in by_phase.items():
        def mx(n):
            v = [fnum(r[n]) for r in rs if not math.isnan(fnum(r[n]))]
            return max(v) if v else math.nan
        p(f"| {ph or '（なし）'} | {len(rs)} | {mx('pile_vol_terrain'):.4f} | {mx('pile_static_mass'):.1f} | {mx('pile_flow_mass'):.1f} |")

    # ---- cut_volume_step ----
    p("\n## cut_volume_step\n")
    cv = [fnum(r["cut_volume_step"]) for r in rec if not math.isnan(fnum(r["cut_volume_step"]))]
    nz = [x for x in cv if x != 0.0]
    p(f"- 行 {len(cv)}、0 の行 {len(cv) - len(nz)}（{(len(cv) - len(nz)) / max(1, len(cv)):.1%}）")
    cr = [fnum(r["cut_volume_step"]) for r in rec if r["phase"] == "running" and not math.isnan(fnum(r["cut_volume_step"]))]
    if cr:
        p(f"- running の行 {len(cr)}、0 の行 {sum(1 for x in cr if x == 0.0)}（{sum(1 for x in cr if x == 0.0) / len(cr):.1%}）")
    if nz:
        p("- 0 でない値 [m³]（最小・5%・25%・中央値・75%・95%・最大）：" + "・".join(f"{x:.3g}" for x in quantiles(nz)))
    # running の足し上げ（ep*.csv の行で。記録は 20 ms ごとの 1 行 ＝ 1 ステップ）
    run = [r for r in ep if r.get("phase") == "running"]
    cut_sum = sum(fnum(r["excavated_volume_step"]) for r in run if not math.isnan(fnum(r["excavated_volume_step"])))
    geo = 0.0
    for r0, r1 in zip(run, run[1:]):
        d, w = fnum(r1["depth"]), fnum(r1["blade_width"])
        dd = fnum(r1["distance"]) - fnum(r0["distance"])
        if d > 0 and dd > 0 and not math.isnan(w):
            geo += d * w * dd
    all_sum = sum(fnum(r["excavated_volume_step"]) for r in ep if not math.isnan(fnum(r["excavated_volume_step"])))
    dist = (fnum(run[-1]["distance"]) - fnum(run[0]["distance"])) if run else math.nan
    p(f"- running（ep*.csv の {len(run)} 行、進んだ距離 {dist:.2f} m）の足し上げ {cut_sum:.3f} m³、エピソード全体 {all_sum:.3f} m³")
    p(f"- Σ depth × blade_width × Δdistance（running、depth > 0）{geo:.3f} m³、足し上げ ÷ これ = {cut_sum / geo if geo > 0 else math.nan:.3f}")
    # ep*.csv の行数と記録の行数（running）の比べ
    rec_run = sum(1 for r in rec if r["phase"] == "running")
    p(f"- 記録の running の行 {rec_run}、ep*.csv の running の行 {len(run)}")

    text = "\n".join(out) + "\n"
    if a.out:
        with open(a.out, "w") as f:
            f.write(text)
    sys.stdout.write(text)
    return 0 if all_ok else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--out", required=True)
    r.add_argument("--duration", type=float, default=300.0, help="記録の長さ [s]（実時間）")
    s = sub.add_parser("summary")
    s.add_argument("--rec", required=True)
    s.add_argument("--ep", required=True)
    s.add_argument("--out")
    a = ap.parse_args()
    if a.cmd == "record":
        record(a)
        return 0
    return summary(a)


if __name__ == "__main__":
    sys.exit(main())
