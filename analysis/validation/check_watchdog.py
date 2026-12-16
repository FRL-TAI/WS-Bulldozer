"""
収集の途中で、Unity の指令の見張り（CommandWatchdog、T83a3）が働いたエピソードを見つける（T83a4）。

使い方（WSL 上で。標準ライブラリだけを使う）:
  python3 check_watchdog.py <実行フォルダ> [<実行フォルダ> …] [--log <Editor.log> …] [--csv 結果.csv]
  python3 check_watchdog.py data/agx242/t83/stop/*/run_* --log data/agx242/t83/stop/unity/Editor.log

  collect_data・estimate_demo の実行フォルダを読む。test_episode の記録（実行フォルダがない）は対象外
  （Editor.log の `[CommandWatchdog] TRIPPED` の行を grep で数える）。

  --log を省くと、Windows 側の Editor.log と Editor-prev.log
  （/mnt/c/Users/<名前>/AppData/Local/Unity/Editor/）を読む。Unity を起動し直すと Editor.log は
  Editor-prev.log に移り、その前のログは消えるので、収集が終わったら（次に Unity を起動する前に）点検するか、
  Editor.log を実行フォルダの外に控えておく。

見張りが働くと、Unity はその指令を 0 にする（走行の速度 0、排土板はその場に保つ）。collect_data はそれに
気づかないので、そのエピソードは status が ok のまま残る。そこで Editor.log の `[CommandWatchdog] TRIPPED` を
エピソードごとに拾い、1 件でもあれば NG にする（notes の decisions/2026-12-16_T83a3の未解決の扱い.md の 4）。

エピソードとの対応の取り方（request_id）:
  - Unity は setup のたびに `[MaterialReadout] ==== setup episode=<名前> request_id=<番号> ====` を出す
    （SimEpisodeManager の logMaterials、既定で有効）。
  - bull_ope の SimInterface は、起動時の時刻（UNIX 時刻 mod 100000）を request_id の初めの値にし、
    setup のたびに 1 足す。実行フォルダの名前 run_YYYYmmdd_HHMMSS は、その少し前か同じ秒の時刻（日本時間。
    estimate_demo では SimInterface の起動と同じ秒になり、1 本目の request_id がフォルダの時刻と等しいことがある）。
  - そこで、フォルダの時刻 T（mod 100000）から START_WINDOW 秒以内（T を含む）で最も小さい request_id を、その実行の
    1 本目とし、そこから 1 ずつ続く request_id を、episodes.jsonl の順に割り当てる。
    途中で止めた・落ちたエピソードは episodes.jsonl に書かれないので、ep*.csv から足す（status は「未完了」）。
    読み込み直しで失敗したエピソード（setup まで行かない）は request_id を使わないので飛ばす。
  - あるエピソードの区間は、その setup の行から、次の setup の行（どの実行でも）またはログの終わりまで。
    その区間の `TRIPPED` を、そのエピソードの作動とする。次のエピソードの読み込み直しの間（setup の前）も
    前のエピソードの区間に入るが、そのとき指令は 0 なので見張りは働かない。
  - setup の行の名前が episodes.jsonl の名前と違う、または割り当てる request_id がログにない場合は、
    対応が取れないので「不明」とし、NG と同じに扱う（回し足すか、ログを確かめる）。

出力：エピソードごとに 判定（OK / NG / 不明）・TRIPPED の件数・動いている間の指令の間隔の最大（stats の行）。
NG か不明が 1 件でもあれば、終了コード 1。

check_recording.py の項目にしなかった理由：check_recording.py は 1 本ずつの CSV を（コンテナでも）読む点検で、
Editor.log は Windows 側にあり、実行フォルダ（episodes.jsonl）とログの組で判定する必要があるため。
"""
import argparse
import csv
import glob
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
ID_MOD = 100000
START_WINDOW = 120   # フォルダの時刻から SimInterface の起動までの許容 [s]

RE_SETUP = re.compile(r"^\[MaterialReadout\] ==== setup episode=(\S+) request_id=(\d+) ====")
RE_TRIP = re.compile(r"^\[CommandWatchdog\] TRIPPED (\S+): (.*)")
RE_STATS = re.compile(r"^\[CommandWatchdog\] stats: max gap while moving cmd_vel=([\d.]+) s, blade_cmd=([\d.]+) s.*trips=(\d+)")
RE_RUN = re.compile(r"run_(\d{8}_\d{6})")
# 読み込み直しの段階で失敗した（setup の指令を送っていない）ときの status の文言（sim_interface.reload_scene）
NO_SETUP_MARKERS = ("シーンの読み込み直し", "boot_id", "AGX_GRID_CONTROL")


def default_logs():
    logs = []
    for d in glob.glob("/mnt/c/Users/*/AppData/Local/Unity/Editor"):
        for name in ("Editor-prev.log", "Editor.log"):
            p = os.path.join(d, name)
            if os.path.exists(p):
                logs.append(p)
    return logs


def parse_log(path):
    """setup の行ごとの区間に分け、区間の TRIPPED・stats を集める。"""
    segs = []
    cur = None
    with open(path, encoding="utf-8", errors="replace", newline="\n") as f:   # 行番号を grep とそろえる（ログに単独の CR がある）
        for n, line in enumerate(f, 1):
            m = RE_SETUP.match(line)
            if m:
                cur = {"log": path, "line": n, "name": m.group(1), "rid": int(m.group(2)),
                       "trips": [], "stats": []}
                segs.append(cur)
                continue
            if cur is None:
                continue
            m = RE_TRIP.match(line)
            if m:
                cur["trips"].append(f"{m.group(1)}: {m.group(2).strip()}（{os.path.basename(path)}:{n}）")
                continue
            m = RE_STATS.match(line)
            if m:
                cur["stats"].append((float(m.group(1)), float(m.group(2)), int(m.group(3))))
    return segs


RE_EPCSV = re.compile(r"^ep(\d{4})_(.+)\.csv$")


def read_episodes(run_dir):
    """episodes.jsonl（collect_data）か demo.jsonl（estimate_demo）の行に、そこにない記録の CSV（途中で止めた・落ちたエピソード）を足して、番号の順に返す。"""
    eps = {}
    for name, key in (("episodes.jsonl", "episode_index"), ("demo.jsonl", "index")):   # collect_data・estimate_demo
        p = os.path.join(run_dir, name)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                for l in f:
                    if l.strip():
                        e = json.loads(l)
                        e.setdefault("episode_index", e.get(key))
                        eps[int(e[key])] = e
    for fn in sorted(os.listdir(run_dir)):
        m = RE_EPCSV.match(fn)
        if not m or fn.endswith(("_heightgrid.csv", "_compaction.csv")):
            continue
        i = int(m.group(1))
        if i not in eps:
            eps[i] = {"episode_index": i, "file": fn, "episode_name": m.group(2),
                      "status": "未完了（episodes.jsonl にない。途中で止めた・落ちた）"}
    return [eps[i] for i in sorted(eps)] or None


def check_run(run_dir, segs_by_rid):
    m = RE_RUN.search(os.path.basename(os.path.normpath(run_dir)))
    eps = read_episodes(run_dir) if os.path.isdir(run_dir) else None
    if not m or eps is None:
        return None, f"{run_dir}: 実行フォルダ（run_YYYYmmdd_HHMMSS と、episodes.jsonl・demo.jsonl か ep*.csv）ではありません"
    t0 = datetime.strptime(m.group(1), "%Y%m%d_%H%M%S").replace(tzinfo=JST).timestamp()
    base = int(t0) % ID_MOD
    first = None
    for k in range(0, START_WINDOW + 1):
        rid = (base + k) % ID_MOD
        if rid in segs_by_rid:
            first = rid
            break
    rows = []
    rid = first
    for ep in eps:
        status = str(ep.get("status", ""))
        row = {"run": os.path.basename(os.path.normpath(run_dir)), "episode_index": ep.get("episode_index"),
               "file": ep.get("file"), "episode_name": ep.get("episode_name"), "status": status,
               "request_id": "", "tripped": "", "max_gap_cmd_vel_s": "", "max_gap_blade_cmd_s": "",
               "verdict": "", "note": ""}
        if any(s in status for s in NO_SETUP_MARKERS):
            row.update(verdict="—", note="setup の前に失敗（request_id を使わない）")
            rows.append(row)
            continue
        seg = segs_by_rid.get(rid) if rid is not None else None
        if seg is None or seg["name"] != ep.get("episode_name"):
            why = ("ログに request_id がない" if seg is None
                   else f"request_id {rid} の setup の名前が {seg['name']}")
            row.update(request_id=rid if rid is not None else "", verdict="不明", note=why)
            rows.append(row)
            if rid is not None:
                rid = (rid + 1) % ID_MOD
            continue
        stats = seg["stats"][0] if seg["stats"] else None
        row.update(request_id=rid, tripped=len(seg["trips"]),
                   max_gap_cmd_vel_s=stats[0] if stats else "", max_gap_blade_cmd_s=stats[1] if stats else "",
                   verdict="NG" if seg["trips"] else "OK",
                   note=" / ".join(seg["trips"]) if seg["trips"] else ("" if stats else "stats の行がない（ログの終わり）"))
        rows.append(row)
        rid = (rid + 1) % ID_MOD
    return rows, None


def main():
    ap = argparse.ArgumentParser(description="見張り（CommandWatchdog）が働いたエピソードを Editor.log から見つける（T83a4）")
    ap.add_argument("runs", nargs="+", help="collect_data の実行フォルダ（run_*）")
    ap.add_argument("--log", nargs="+", default=None, help="Unity の Editor.log（既定は Windows 側の Editor-prev.log・Editor.log）")
    ap.add_argument("--csv", default=None, help="結果を CSV に書く（実行フォルダの外に置く）")
    a = ap.parse_args()

    logs = a.log or default_logs()
    if not logs:
        sys.exit("Editor.log が見つかりません。--log で指定してください")
    segs_by_rid = {}
    for p in logs:
        for s in parse_log(p):
            if s["rid"] in segs_by_rid:   # 同じ request_id の setup の再送は Unity が無視するので、ふつうは 1 回
                segs_by_rid[s["rid"]]["trips"] += s["trips"]
                segs_by_rid[s["rid"]]["stats"] += s["stats"]
            else:
                segs_by_rid[s["rid"]] = s
    print(f"ログ: {', '.join(logs)}（setup の行 {len(segs_by_rid)} 件）")

    all_rows, bad = [], 0
    for run in a.runs:
        rows, err = check_run(run, segs_by_rid)
        if err:
            print(err)
            bad += 1
            continue
        all_rows += rows
    print(f"\n{'判定':4s} {'実行':24s} {'番号':>4s} {'request_id':>10s} {'TRIPPED':>7s} {'間隔の最大 [s]':>14s}  status / 備考")
    for r in all_rows:
        gap = f"{r['max_gap_cmd_vel_s']}" if r["max_gap_cmd_vel_s"] != "" else "—"
        print(f"{r['verdict']:4s} {r['run']:24s} {r['episode_index']!s:>4s} {r['request_id']!s:>10s} "
              f"{r['tripped']!s:>7s} {gap:>14s}  {r['status']}{(' / ' + r['note']) if r['note'] else ''}")
        if r["verdict"] in ("NG", "不明"):
            bad += 1
    n = {v: sum(r["verdict"] == v for r in all_rows) for v in ("OK", "NG", "不明", "—")}
    print(f"\nOK {n['OK']}・NG {n['NG']}・不明 {n['不明']}・setup 前の失敗 {n['—']}")
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()) if all_rows else ["run"])
            w.writeheader()
            w.writerows(all_rows)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
