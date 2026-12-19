"""T83b4 段3：twist_compare.py の CSV から、twist と位置の差分（窓 0.1 s）を比べる表と図を作る。

使い方（WSL の pinn の仮想環境で）:
  python3 analysis/validation/twist_compare_report.py data/agx242/t83/twist
入力：<dir>/compare_episode.csv（collect_data の裏で記録）、<dir>/compare_drive.csv（--drive）、
      <dir>/run_*/ep0000_*.csv（記録の v_forward を twist と照らす）
出力：<dir>/report_twist.md、<dir>/fig_v_forward.png
"""
import glob
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'pinn'))
import jpfont  # noqa: E402

SPR_R = 0.28 + 0.07   # スプロケットの半径 + 0.07 m（TrackTwistCommandConvertor と同じ）


def lag_xcorr(a, b, dt, max_lag=0.3):
    """b が a より何 s 遅れているか（相互相関の最大）。a・b は等間隔の系列"""
    a = a - a.mean(); b = b - b.mean()
    ks = range(0, int(max_lag / dt) + 1)
    cs = [np.dot(a[:len(a) - k], b[k:]) / (len(a) - k) for k in ks]
    k = int(np.argmax(cs))
    return k * dt


def main(d):
    out = []
    ep = pd.read_csv(os.path.join(d, 'compare_episode.csv'))
    # 読み込み直しの後（時刻が戻った後）だけを使う
    back = np.where(np.diff(ep['t'].to_numpy()) < 0)[0]
    if len(back):
        ep = ep.iloc[back[-1] + 1:]
    ep = ep.drop_duplicates('t')
    run = ep[ep['phase'] == 'running'].dropna(subset=['df_fwd'])
    diff = run['tw_fwd'] - run['df_fwd']
    t = run['t'].to_numpy()
    dt = float(np.median(np.diff(t)))
    # 等間隔に直してから遅れを求める
    tg = np.arange(t[0], t[-1], 0.01)
    lag = lag_xcorr(np.interp(tg, t, run['tw_fwd']), np.interp(tg, t, run['df_fwd']), 0.01)
    out.append('# T83b4 段3：twist と位置の差分の比較\n')
    out.append(f'## 1. エピソード（collect_data、ex_design_d12_base、dirt_1）の running（{len(run)} 行、global_pose の間隔の中央値 {dt*1000:.1f} ms）\n')
    out.append('| 量 | twist | 差分（窓 0.1 s） | twist − 差分 |')
    out.append('| --- | --- | --- | --- |')
    for k, lab in [('fwd', 'v_forward [m/s]'), ('lat', 'v_lateral [m/s]'), ('wz', 'wz [rad/s]')]:
        a, b = run[f'tw_{k}'], run[f'df_{k}']
        out.append(f'| {lab} の平均 ± 標準偏差 | {a.mean():+.4f} ± {a.std():.4f} | {b.mean():+.4f} ± {b.std():.4f} | {(a-b).mean():+.4f} |')
    out.append(f'\n- v_forward の平均の差 {diff.mean():+.4f} m/s、RMSE {np.sqrt((diff**2).mean()):.4f} m/s、'
               f'相互相関で求めた差分の遅れ {lag*1000:.0f} ms')
    spr = (run['spr_r'] + run['spr_l']) / 2 * SPR_R
    out.append(f'- スプロケットの角速度 × {SPR_R:.2f} m ÷ twist の v_forward：中央値 {np.median(spr / run["tw_fwd"]):.3f}'
               f'（1 − 滑り率に当たる値の逆数。報告のみ）')

    # 記録の v_forward と twist を照らす
    csvs = sorted(glob.glob(os.path.join(d, 'run_*', 'ep0000_*.csv')))
    csvs = [c for c in csvs if 'heightgrid' not in c]
    if csvs:
        rec = pd.read_csv(csvs[0])
        rr = rec[rec['phase'] == 'running']
        m = pd.merge_asof(rr.sort_values('pose_stamp')[['pose_stamp', 'v_forward']],
                          ep[['t', 'tw_fwd']].sort_values('t'), left_on='pose_stamp', right_on='t', direction='nearest')
        e = (m['v_forward'] - m['tw_fwd']).abs()
        out.append(f'- 記録（{os.path.basename(csvs[0])}、{len(rec.columns)} 列）の v_forward と、同じ stamp の twist の差：'
                   f'最大 {e.max():.2e} m/s（{len(m)} 行）')

    dr = pd.read_csv(os.path.join(d, 'compare_drive.csv')).drop_duplicates('t')
    out.append('\n## 2. 前進・後退・旋回（twist_compare.py --drive、各区間の後半の平均）\n')
    out.append('| 区間 | 指令 v / w | twist v_forward | 差分 v_forward | twist v_lateral | twist wz | 差分 wz | 符号 |')
    out.append('| --- | --- | --- | --- | --- | --- | --- | --- |')
    for ph, g in dr.groupby('phase', sort=False):
        g = g.iloc[len(g) // 2:]
        v, w = g['cmd_v'].iloc[-1], g['cmd_w'].iloc[-1]
        ok = ''
        if v > 0: ok = 'OK' if g['tw_fwd'].mean() > 0 else 'NG'
        elif v < 0: ok = 'OK' if g['tw_fwd'].mean() < 0 else 'NG'
        elif w > 0: ok = 'OK' if g['tw_wz'].mean() > 0 else 'NG'
        elif w < 0: ok = 'OK' if g['tw_wz'].mean() < 0 else 'NG'
        out.append(f'| {ph} | {v:+.2f} / {w:+.4f} | {g["tw_fwd"].mean():+.4f} | {g["df_fwd"].mean():+.4f} | '
                   f'{g["tw_lat"].mean():+.4f} | {g["tw_wz"].mean():+.4f} | {g["df_wz"].mean():+.4f} | {ok} |')

    # 図
    plt = jpfont.setup()
    fig, axes = plt.subplots(2, 1, figsize=(10, 6.5), constrained_layout=True)
    t0 = run['t'].iloc[0]
    sub = ep[(ep['t'] >= t0 - 3) & (ep['t'] <= run['t'].iloc[-1] + 3)]
    ax = axes[0]
    for ph, col in [('lowering', '#ddd'), ('running', '#eef4fb'), ('raising', '#f4eee6')]:
        s = sub[sub['phase'] == ph]
        if len(s):
            ax.axvspan(s['t'].min() - t0, s['t'].max() - t0, color=col, lw=0)
            ax.text((s['t'].min() + s['t'].max()) / 2 - t0, 0.62, ph, ha='center', fontsize=9, color='#555')
    ax.plot(sub['t'] - t0, sub['cmd_v'], color='#999', lw=1, ls='--', label='指令 cmd_vel.linear.x')
    ax.plot(sub['t'] - t0, sub['df_fwd'], color='#d95f02', lw=1, label='位置の差分（窓 0.1 s、T83b4 より前）')
    ax.plot(sub['t'] - t0, sub['tw_fwd'], color='#1b6ac9', lw=1, label='twist（T83b4 から）')
    ax.set_ylim(-0.1, 0.7)
    ax.set_xlabel('running の始まりからの時刻 [s]（シミュレーション時刻）')
    ax.set_ylabel('v_forward [m/s]')
    ax.set_title('エピソード（ex_design_d12_base、dirt_1）')
    ax.legend(loc='lower center', fontsize=8, ncol=3)
    ax = axes[1]
    z = sub[(sub['t'] >= t0 - 0.5) & (sub['t'] <= t0 + 3)]
    ax.plot(z['t'] - t0, z['cmd_v'], color='#999', lw=1, ls='--')
    ax.plot(z['t'] - t0, z['df_fwd'], color='#d95f02', lw=1.2, marker='.', ms=3)
    ax.plot(z['t'] - t0, z['tw_fwd'], color='#1b6ac9', lw=1.2, marker='.', ms=3)
    ax.set_xlabel('running の始まりからの時刻 [s]')
    ax.set_ylabel('v_forward [m/s]')
    ax.set_title(f'走り出しの拡大（差分の遅れ {lag*1000:.0f} ms）')
    fig.savefig(os.path.join(d, 'fig_v_forward.png'), dpi=130)
    out.append('\n![v_forward の比較](fig_v_forward.png)\n')
    open(os.path.join(d, 'report_twist.md'), 'w').write('\n'.join(out) + '\n')
    print('\n'.join(out))


if __name__ == '__main__':
    main(sys.argv[1])
