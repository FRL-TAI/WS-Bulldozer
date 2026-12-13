#!/usr/bin/env python3
"""T64：高さのグリッドが届かない記録と、lowering が 0 行の記録を一覧にする（新しい収集なし）。

対象：data/design/t61〜t63 の 12 cm の記録（run_* フォルダの ep*.csv）。
出力：エピソードごとの表（グリッドの有無・行数、lowering の行数、phase の遷移、
      最初の行の時刻・刃先の深さ）と、4種類の本数。

使い方：python3 analysis/design/diag_t64_grid_lowering.py [--out data/design/t64]
"""
import argparse
import csv
import glob
import json
import os
import re
from collections import Counter

ROOT = os.path.join(os.path.dirname(__file__), '..', '..')


def phase_runs(rows):
    """phase の遷移を [(phase, 開始の行, 開始の sim_time, 行数)] で返す。"""
    out = []
    for i, r in enumerate(rows):
        ph = r['phase']
        if not out or out[-1][0] != ph:
            out.append([ph, i, float(r['sim_time']), 0])
        out[-1][3] += 1
    return out


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return float('nan')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(ROOT, 'data', 'design', 't64'))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    recs = []
    for t in ('t61', 't62', 't63'):
        for run in sorted(glob.glob(os.path.join(ROOT, 'data', 'design', t, 'run_*'))):
            if 'd12' not in os.path.basename(run):
                continue
            cfg = json.load(open(os.path.join(run, 'config.json')))
            for f in sorted(glob.glob(os.path.join(run, 'ep*_*.csv'))):
                if f.endswith('_heightgrid.csv'):
                    continue
                m = re.match(r'ep(\d+)_(.+)\.csv', os.path.basename(f))
                idx, name = int(m.group(1)), m.group(2)
                rows = list(csv.DictReader(open(f)))
                g = f[:-4] + '_heightgrid.csv'
                g_rows = 0
                g_first = g_first_phase = None
                g_phases = Counter()
                if os.path.exists(g):
                    with open(g) as fh:
                        rd = csv.DictReader(fh)
                        times = []
                        for r in rd:
                            g_rows += 1
                            if not times or times[-1] != r['sim_time']:
                                times.append(r['sim_time'])
                                g_phases[r['phase']] += 1
                                if g_first is None:
                                    g_first, g_first_phase = float(r['sim_time']), r['phase']
                pr = phase_runs(rows)
                n_low = sum(1 for r in rows if r['phase'] == 'lowering')
                # 最初の行が前の phase（reloading）のままのことがあるので、それを飛ばす
                body = [r for r in rows if r['phase'] != 'reloading']
                first = body[0] if body else {}
                recs.append(dict(
                    task=t, run=os.path.basename(run), idx=idx, name=name,
                    point=name.replace('ex_design_d12_', ''),
                    seed=first.get('seed', ''), run_seed=cfg['args']['seed'],
                    rows=len(rows), n_lowering=n_low,
                    grid=os.path.exists(g), grid_rows=g_rows,
                    grid_snaps=sum(g_phases.values()),
                    grid_first_t=g_first, grid_first_phase=g_first_phase,
                    grid_phases=dict(g_phases),
                    first_t=fnum(first.get('sim_time')),
                    first_phase=first.get('phase'),
                    first_edge_z=fnum(first.get('edge_z')),
                    first_depth=fnum(first.get('target_depth')),
                    # 最初の行の刃先の、目標の高さ（ground_h0 − target_depth）からのずれ [m]
                    first_err=fnum(first.get('edge_z')) - (fnum(first.get('ground_h0')) - fnum(first.get('target_depth'))),
                    phases=' → '.join(f"{p}@{i}({t0:.2f}s,{n})" for p, i, t0, n in pr),
                ))

    # 前のエピソードとの関係（同じ run の中の順番）
    by_run = {}
    for r in recs:
        by_run.setdefault(r['run'], []).append(r)
    for run, rs in by_run.items():
        rs.sort(key=lambda r: r['idx'])
        for k, r in enumerate(rs):
            r['order'] = k
            r['prev_name'] = rs[k - 1]['point'] if k else '-'

    def kind(r):
        return ('グリッドあり' if r['grid'] and r['grid_snaps'] > 0 else 'グリッドなし') + \
            '×' + ('lowering 0' if r['n_lowering'] == 0 else 'lowering あり')

    cnt = Counter(kind(r) for r in recs)
    lines = ['# T64 高さのグリッドと lowering 0 行の一覧', '',
             f'記録：{len(recs)} 本（t61〜t63 の 12 cm）', '',
             '| 種類 | 本数 |', '|---|---|']
    for k in ('グリッドなし×lowering 0', 'グリッドなし×lowering あり',
              'グリッドあり×lowering 0', 'グリッドあり×lowering あり'):
        lines.append(f'| {k} | {cnt.get(k, 0)} |')
    lines += ['', '## 正常でない記録（lowering 0 またはグリッドなし）', '',
              '| task | run | ep | 順番 | 点 | seed | 前の点 | 行数 | lowering | グリッド（回） | グリッド最初の時刻・phase | CSV 最初の時刻・phase | 遷移 |',
              '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for r in recs:
        if r['n_lowering'] == 0 or not r['grid'] or r['grid_snaps'] == 0:
            lines.append(f"| {r['task']} | {r['run'][-14:]} | {r['idx']} | {r['order']} | {r['point']} | {r['seed']} | {r['prev_name']} | {r['rows']} | {r['n_lowering']} | {r['grid_snaps'] if r['grid'] else 'ファイルなし'} | {r['grid_first_t']}・{r['grid_first_phase']} | {r['first_t']:.2f}・{r['first_phase']} | {r['phases']} |")
    lines += ['', '## 全記録の要約（lowering の行数・最初の時刻）', '']
    low = Counter(r['n_lowering'] for r in recs)
    lines.append('lowering の行数の分布：' + '、'.join(f'{k} 行 {v} 本' for k, v in sorted(low.items())))
    ok = [r for r in recs if r['n_lowering'] > 0 and r['grid_snaps'] > 0]
    if ok:
        ft = sorted(r['first_t'] for r in ok)
        gt = sorted(r['grid_first_t'] for r in ok)
        lines.append(f'正常な記録の CSV 最初の sim_time：{ft[0]:.2f}〜{ft[-1]:.2f} s、グリッド最初の sim_time：{gt[0]:.2f}〜{gt[-1]:.2f} s')
        lines.append('正常な記録のグリッド最初の phase：' + str(Counter(r['grid_first_phase'] for r in ok)))
        lines.append('正常な記録の遷移の例：' + ok[0]['phases'])
    # 最初の行の刃先のずれと、lowering の行数・グリッドの有無の関係
    lines += ['', '## 最初の行の刃先の、目標からのずれ（|err|、LOWER_TOLERANCE 0.01 m）', '',
              '| 種類 | 本数 | |err| の最小 | |err| の最大 |', '|---|---|---|---|']
    for k in ('グリッドなし×lowering 0', 'グリッドあり×lowering 0', 'グリッドあり×lowering あり'):
        e = [abs(r['first_err']) for r in recs if kind(r) == k]
        if e:
            lines.append(f'| {k} | {len(e)} | {min(e)*100:.2f} cm | {max(e)*100:.2f} cm |')
    for thr in (0.01,):
        a = sum(1 for r in recs if abs(r['first_err']) < thr and r['n_lowering'] == 0)
        b = sum(1 for r in recs if abs(r['first_err']) < thr and r['n_lowering'] > 0)
        c = sum(1 for r in recs if abs(r['first_err']) >= thr and r['n_lowering'] == 0)
        d = sum(1 for r in recs if abs(r['first_err']) >= thr and r['n_lowering'] > 0)
        lines.append('')
        lines.append(f'|err| < {thr} m：lowering 0 が {a} 本・あり が {b} 本。|err| ≥ {thr} m：lowering 0 が {c} 本・あり が {d} 本')
    # 走行の順番（run の中）でのかたより
    lines += ['', '## run ごとの本数', '', '| run | 本数 | lowering 0 | グリッドなし |', '|---|---|---|---|']
    for run, rs in sorted(by_run.items()):
        lines.append(f"| {run} | {len(rs)} | {sum(r['n_lowering']==0 for r in rs)} | {sum(not r['grid_snaps'] for r in rs)} |")
    open(os.path.join(args.out, 'diag_t64.md'), 'w').write('\n'.join(lines) + '\n')
    with open(os.path.join(args.out, 'diag_t64.csv'), 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=[k for k in recs[0] if k != 'grid_phases'] + ['kind'],
                           extrasaction='ignore')
        w.writeheader()
        for r in recs:
            w.writerow({**r, 'kind': kind(r)})
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
