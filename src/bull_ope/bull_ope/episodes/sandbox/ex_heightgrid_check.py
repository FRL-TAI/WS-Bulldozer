"""
【T57：高さのグリッドの確認】phase1 の pile_push の基準（ex_ident_pile_push_base）と同じ設定で、
高さのグリッド（Unity の HeightGridProbe、<名前>_heightgrid.csv）も記録するエピソード（要 AGX_GRID_CONTROL）。

盛土：開始時の刃先から 3 m、長さ 2 m・高さ 0.3 m・幅 3.0 m。深さ 2 cm、0.5 m/s、14 m。締固めの記録も取る（基準と同じ）。
決定：notes の decisions/2026-12-12_T55の結果とT56の設計の見直し.md（T57）
"""
from .ex_ident_pile_push import IdentPilePush_base


class HeightGridCheckPilePush(IdentPilePush_base):
    """ex_ident_pile_push_base ＋ 高さのグリッドの記録"""
    name = "ex_heightgrid_check_pile_push"
    description = "【T57】ex_ident_pile_push_base と同じ設定で、高さのグリッドも記録する"
    RECORD_HEIGHT_GRID = True
