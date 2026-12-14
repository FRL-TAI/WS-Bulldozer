"""
T74 手順1：AGX の設定の書き出し（Unity は読み出しだけ。Play・シーンの変更なし）。

置き場所: analysis/physics/settings_t74.py
使い方（ワークスペース直下、WSL の仮想環境）:
  ~/frl/projects/pinn/.venv/bin/python analysis/physics/settings_t74.py [Editor.log のパス]
読むもの：
- Unity の Editor.log にある [MaterialReadout] の setup のブロック（SimEpisodeManager が setup のたびに出す。T1 の仕組み）。
  T66 の収集（episode 名 ex_pinn_t66_*）のブロックだけを使い、(c, φ) を振ったときに変わる値・変わらない値を調べる。
- DataCollectionScene.unity の d37pxi_24 の DeformableTerrainShovel（top edge・cutting edge・cutting direction）を blade_link の座標に直す。
出力：data/physics/t74/settings_t74.md・.json
"""
import json
import math
import os
import re
import sys

import numpy as np

WS = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OUT = os.path.join(WS, "data/physics/t74")
LOG = sys.argv[1] if len(sys.argv) > 1 else "/mnt/c/Users/rikut/AppData/Local/Unity/Editor/Editor.log"
SCENE = "/mnt/c/Users/rikut/Documents/FRL-Research/OperaSim-AGX-TAI/Assets/Research/DataCollection/Scenes/DataCollectionScene.unity"
SHOVEL_ID = "659973830"            # d37pxi_24/base_link/body_link/blade_arm_link/blade_link の DeformableTerrainShovel


def kv(line):
    return dict(re.findall(r"(get\w+)=([^ ]+)", line))


def read_log():
    blocks, cur = [], None
    for line in open(LOG, encoding="utf-8", errors="replace"):
        if "[MaterialReadout] ==== setup episode=" in line:
            cur = {"ep": re.search(r"episode=(\S+)", line).group(1), "lines": []}
            blocks.append(cur)
        elif "[MaterialReadout] ====" in line:
            cur = None
        elif cur is not None and "[MaterialReadout]" in line:
            cur["lines"].append(line.rstrip("\n"))
    t66 = [b for b in blocks if b["ep"].startswith("ex_pinn_t66")]
    rows = []
    for b in t66:
        r = {"ep": b["ep"], "cm": {}}
        for l in b["lines"]:
            for tag in ("bulk [", "compaction [", "excavation_contact [", "terrain_properties [", "shovel [Shovel]", "particle ["):
                if tag in l:
                    r[tag.split(" ")[0]] = kv(l)
            if "registered[" in l:
                d = kv(l)
                r["cm"][(d.get("getMaterial1"), d.get("getMaterial2"))] = (float(d["getFrictionCoefficient"]), float(d["getAdhesion"]))
        rows.append(r)
    return rows


def summarize(rows, sec):
    """sec の項目ごとに、T66 の全ブロックで一定か（一定なら値、変わるなら範囲）"""
    out = {}
    keys = sorted({k for r in rows if sec in r for k in r[sec]})
    for k in keys:
        vals = [r[sec][k] for r in rows if sec in r and k in r[sec]]
        u = sorted(set(vals))
        if len(u) == 1:
            out[k] = u[0]
        else:
            try:
                f = [float(v) for v in vals]
                out[k] = f"変わる（{min(f):.6g}〜{max(f):.6g}）"
            except ValueError:
                out[k] = f"変わる（{len(u)} 通り）"
    return out


def scene_geom():
    s = open(SCENE, encoding="utf-8").read()
    docs = re.split(r"\n--- !u!(\d+) &(\d+)[^\n]*", s)
    objs = {docs[i + 1]: (docs[i], docs[i + 2]) for i in range(1, len(docs), 3)}
    tfmap = {}
    for k, (t, b) in objs.items():
        m = re.search(r"m_GameObject: \{fileID: (\d+)\}", b)
        if t == "4" and m:
            tfmap[m.group(1)] = k

    def name(go):
        m = re.search(r"m_Name: (.*)", objs[go][1])
        return m.group(1) if m else "?"

    def vec(b, key):
        m = re.search(key + r": \{x: ([-\d.eE]+), y: ([-\d.eE]+), z: ([-\d.eE]+)(?:, w: ([-\d.eE]+))?\}", b)
        return [float(x) for x in m.groups() if x is not None]

    def rot(q):
        x, y, z, w = q
        return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])

    def to_blade(go, p):
        p = np.array(p, float)
        tf = tfmap[go]
        while tf and tf != "0":
            b = objs[tf][1]
            if name(re.search(r"m_GameObject: \{fileID: (\d+)\}", b).group(1)) == "blade_link":
                return p
            p = rot(vec(b, "m_LocalRotation")) @ p + np.array(vec(b, "m_LocalPosition"))
            tf = re.search(r"m_Father: \{fileID: (\d+)\}", b).group(1)
        raise RuntimeError("blade_link が見つからない")

    b = objs[SHOVEL_ID][1]
    pts = {}
    for key in ("m_topEdge", "m_cuttingEdge", "m_cuttingDirection"):
        seg = b.split(key + ":")[1]
        par = re.findall(r"m_parent: \{fileID: (\d+)\}", seg)[:2]
        lp = re.findall(r"m_localPosition: \{x: ([-\d.eE]+), y: ([-\d.eE]+), z: ([-\d.eE]+)\}", seg)[:2]
        pts[key] = [to_blade(par[i], [float(v) for v in lp[i]]) for i in range(2)]
    te, ce = pts["m_topEdge"], pts["m_cuttingEdge"]
    cd = pts["m_cuttingDirection"][1] - pts["m_cuttingDirection"][0]
    chord = te[0] - ce[0]
    # blade_link の座標：y 上、z 前。角は水平からの角
    return dict(top_edge=[p.round(4).tolist() for p in te], cutting_edge=[p.round(4).tolist() for p in ce],
                width=float(abs(ce[0][0] - ce[1][0])), chord_len=float(np.linalg.norm(chord)),
                chord_deg_from_back=float(math.degrees(math.atan2(chord[1], -chord[2]))),
                tooth_dir=(cd / np.linalg.norm(cd)).round(4).tolist(),
                tooth_deg_up_forward=float(math.degrees(math.atan2(cd[1], cd[2]))))


def main():
    os.makedirs(OUT, exist_ok=True)
    rows = read_log()
    eps = sorted({r["ep"] for r in rows})
    J = {"log": LOG, "n_blocks": len(rows), "n_episodes": len(eps)}
    for sec in ("bulk", "compaction", "excavation_contact", "terrain_properties", "shovel", "particle"):
        J[sec] = summarize(rows, sec)
    cm = {}
    for key in sorted({k for r in rows for k in r["cm"]}, key=str):
        v = [(r["cm"][key], float(r["bulk"]["getCohesion"])) for r in rows if key in r["cm"]]
        fr = sorted({x[0][0] for x in v})
        ad = [x[0][1] for x in v]
        cm[" × ".join(key)] = dict(friction=fr, adhesion_min=min(ad), adhesion_max=max(ad),
                                    adhesion_eq_c=sum(abs(x[0][1] - x[1]) < 1 for x in v), n=len(v))
    J["contact_materials"] = cm
    J["scene"] = scene_geom()
    json.dump(J, open(os.path.join(OUT, "settings_t74.json"), "w"), ensure_ascii=False, indent=1)
    L = [f"# T74 手順1：AGX の設定（settings_t74.py の出力）\n",
         f"Editor.log の T66 の setup のブロック {len(rows)} 個（{len(eps)} 本、回し直しを含む）。一定の値はそのまま、変わる値は範囲。\n"]
    for sec in ("bulk", "excavation_contact", "shovel", "terrain_properties", "compaction", "particle"):
        L.append(f"## {sec}\n")
        L += [f"- {k}: {v}" for k, v in J[sec].items()]
        L.append("")
    L.append("## 接触材料（シミュレーションに登録されているもの）\n")
    L.append("| 組み合わせ | 摩擦係数 | 付着 [Pa] の範囲 | 付着 = c のブロック |")
    L.append("|---|---|---|---|")
    for k, v in cm.items():
        L.append(f"| {k} | {', '.join(f'{x:g}' for x in v['friction'])} | {v['adhesion_min']:g}〜{v['adhesion_max']:g} | {v['adhesion_eq_c']}/{v['n']} |")
    L.append("\n## 刃の幾何（シーン、blade_link の座標：y 上・z 前）\n")
    L += [f"- {k}: {v}" for k, v in J["scene"].items()]
    open(os.path.join(OUT, "settings_t74.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
