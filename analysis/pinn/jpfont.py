"""
WSL 側の仮想環境の matplotlib で日本語を出すための設定（T67）。

WSL（Ubuntu）には日本語フォントがないので、Windows 側のフォント（BIZ UDGothic など）があれば読み込む。
コンテナ（Noto Sans CJK JP あり）ではそのまま使える。
"""
import os

CANDIDATES = [
    "/mnt/c/Windows/Fonts/BIZ-UDGothicR.ttc",
    "/mnt/c/Windows/Fonts/YuGothR.ttc",
    "/mnt/c/Windows/Fonts/meiryo.ttc",
]


def setup():
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import font_manager
    import matplotlib.pyplot as plt
    names = []
    for p in CANDIDATES:
        if os.path.exists(p):
            font_manager.fontManager.addfont(p)
            names.append(font_manager.FontProperties(fname=p).get_name())
            break
    avail = {f.name for f in font_manager.fontManager.ttflist}
    names += [n for n in ("Noto Sans CJK JP", "IPAexGothic") if n in avail]
    plt.rcParams["font.family"] = names + ["DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    return plt
