"""T58：水準・点ごとの −F_x・−F_z の平均（盛土の前・後）と、基準の区切りの雑音（区切りの標準偏差の RMS）。ρ・c の J の大きさの目安"""
import sys, os
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_t58 as T
for lv in sys.argv[1:] or ["m2", "d0", "d2", "d5", "p1"]:
    eps, info = T.load(lv, T.CS.BIN)
    print(f"== {lv}")
    for ch in ("Fx", "Fz", "lift", "drive"):
        segs = T.CS.common_segments(eps, ch, lambda s: True)
        pre = [s for s in segs if info["x0"][s] < 3.0]; post = [s for s in segs if info["x0"][s] >= 3.0]
        line = []
        for pt in T.CS.POINTS:
            a = np.array([[e[ch][s] for s in segs] for e in eps[pt]])
            ip = [segs.index(s) for s in pre]; iq = [segs.index(s) for s in post]
            line.append(f"{pt} {a[:, ip].mean() if ip else np.nan:6.2f}/{a[:, iq].mean():6.2f}")
        b = np.array([[e[ch][s] for s in segs] for e in eps["base"]])
        sd = np.sqrt(np.mean(b.std(axis=0, ddof=1) ** 2))
        print(f" {ch:5s} 前/後: " + "  ".join(line) + f"  | 雑音 {sd:.2f}")
