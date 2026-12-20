"""
収集の途中で、Unity の指令の見張り（CommandWatchdog、T83a3）が働いたエピソードを見つける（T83a4）。

使い方（WSL 上で。標準ライブラリだけを使う）:
  python3 check_watchdog.py <実行フォルダ か test_episode の記録の CSV> […] [--log <Editor.log> …] [--csv 結果.csv]
  python3 check_watchdog.py data/agx242/t83/stop/*/run_* --log data/agx242/t83/stop/unity/Editor.log
  python3 check_watchdog.py data/agx242/test/20261221_120000_stress_short.csv

  collect_data・estimate_demo の実行フォルダ（run_*）と、test_episode の記録の CSV（<日時>_<名前>.csv）を読む。

  --log を省くと、Windows 側の Editor.log と Editor-prev.log
  （/mnt/c/Users/<名前>/AppData/Local/Unity/Editor/）を読む。Unity を起動し直すと Editor.log は
  Editor-prev.log に移り、その前のログは消えるので、収集が終わったら（次に Unity を起動する前に）点検するか、
  Editor.log を実行フォルダの外に控えておく。

見張りが働くと、Unity はその指令を 0 にする（走行の速度 0、排土板はその場に保つ）。collect_data はそれに
気づかないので、そのエピソードは status が ok のまま残る。そこで Editor.log の `[CommandWatchdog] TRIPPED` を
エピソードごとに拾い、1 件でもあれば NG にする（notes の decisions/2026-12-16_T83a3の未解決の扱い.md の 4）。

エピソードとの対応の取り方（(run, request_id)。T83b9 の R3。notes decisions/2026-12-21_Endpointとrequest_idの直し方.md）:
  - bull_ope は setup の指令に実行の名前（collect_data・estimate_demo は実行フォルダの名前 run_*、test_episode は
    test_<記録のファイル名>）を入れ、Unity は setup のたびに
    `[MaterialReadout] ==== setup run=<名前> episode=<名前> request_id=<番号> ====` を出す
    （SimEpisodeManager の logMaterials、既定で有効）。
  - collect_data・estimate_demo は、エピソードごとに送った setup の番号を episodes.jsonl・demo.jsonl の request_ids に書く
    （E3 のやり直しで 2 つになりうる）。その (run, request_id) の setup の区間を、そのエピソードのものとする。
    request_ids がない行（途中で止めた・落ちたエピソードで ep*.csv にだけあるもの）は、その run の setup のうち、
    前のエピソードより後で、名前が合う最初のものを使う。
  - 時刻に頼らないので、実行を続けて始めてよい（前の「120 s あける」規則はなくした）。

古いログ（run= のない setup の行。T83b9 より前）の対応の取り方（request_id だけ）:
  - Unity は setup のたびに `[MaterialReadout] ==== setup episode=<名前> request_id=<番号> ====` を出していた。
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
START_WINDOW = 120   # 古いログ（run= なし）だけで使う：フォルダの時刻から SimInterface の起動までの許容 [s]

RE_SETUP = re.compile(r"^\[MaterialReadout\] ==== setup (?:run=(\S+) )?episode=(\S+) request_id=(\d+) ====")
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
                cur = {"log": path, "line": n, "run": m.group(1), "name": m.group(2), "rid": int(m.group(3)),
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


def judge(row, segs):
    """1 つのエピソードの setup の区間（やり直しで複数ありうる）から判定を入れる"""
    trips = [t for sg in segs for t in sg["trips"]]
    stats = [st for sg in segs for st in sg["stats"]]
    gap_v = max((st[0] for st in stats), default="")
    gap_b = max((st[1] for st in stats), default="")
    row.update(request_id="+".join(str(sg["rid"]) for sg in segs), tripped=len(trips),
               max_gap_cmd_vel_s=gap_v, max_gap_blade_cmd_s=gap_b,
               verdict="NG" if trips else "OK",
               note=" / ".join(trips) if trips else ("" if stats else "stats の行がない（ログの終わり）"))


def check_test_csv(path, segs_by_run):
    """test_episode の記録の CSV（1 本）。run は test_<ファイル名>"""
    stem = os.path.splitext(os.path.basename(path))[0]
    run = f"test_{stem}"
    name = stem.split("_", 2)[2] if stem.count("_") >= 2 else stem
    row = {"run": run, "episode_index": 0, "file": os.path.basename(path), "episode_name": name, "status": "(test_episode)",
           "request_id": "", "tripped": "", "max_gap_cmd_vel_s": "", "max_gap_blade_cmd_s": "", "verdict": "", "note": ""}
    segs = segs_by_run.get(run)
    if not segs:
        row.update(verdict="不明", note=f"ログに run={run} の setup の行がない（T83b9 より前の記録か、ログが違う）")
    elif any(sg["name"] != name for sg in segs):
        row.update(verdict="不明", note=f"run={run} の setup の名前が {sorted({sg['name'] for sg in segs})}")
    else:
        judge(row, segs)
    return [row], None


def check_run_by_name(run_dir, eps, segs):
    """(run, request_id) で引く（R3）。segs はその run の setup の区間（ログの順）"""
    run = os.path.basename(os.path.normpath(run_dir))
    by_rid = {}
    for sg in segs:
        by_rid.setdefault(sg["rid"], []).append(sg)
    rows, pos = [], 0   # pos：まだ使っていない区間の始まり（ログの順）
    for ep in eps:
        status = str(ep.get("status", ""))
        row = {"run": run, "episode_index": ep.get("episode_index"),
               "file": ep.get("file"), "episode_name": ep.get("episode_name"), "status": status,
               "request_id": "", "tripped": "", "max_gap_cmd_vel_s": "", "max_gap_blade_cmd_s": "",
               "verdict": "", "note": ""}
        ids = ep.get("request_ids")
        if ids is None:   # episodes.jsonl にない（途中で止めた・落ちた）：前のエピソードより後で名前が合う最初の区間
            cand = [k for k in range(pos, len(segs)) if segs[k]["name"] == ep.get("episode_name")]
            ids = [segs[cand[0]]["rid"]] if cand else []
        if not ids:
            row.update(verdict="—", note="setup の前に失敗（request_id を使わない）")
            rows.append(row)
            continue
        found = [sg for r in ids for sg in by_rid.get(r, [])]
        missing = [r for r in ids if r not in by_rid]
        wrong = sorted({sg["name"] for sg in found if sg["name"] != ep.get("episode_name")})
        if missing or wrong:
            row.update(request_id="+".join(map(str, ids)), verdict="不明",
                       note=(f"ログに run={run} の request_id {missing} がない" if missing
                             else f"setup の名前が {wrong}"))
        else:
            judge(row, found)
            pos = max(pos, max(segs.index(sg) for sg in found) + 1)
        rows.append(row)
    return rows, None


def check_run(run_dir, segs_by_rid, segs_by_run=None):
    if os.path.isfile(run_dir) and run_dir.endswith(".csv"):
        return check_test_csv(run_dir, segs_by_run or {})
    eps0 = read_episodes(run_dir) if os.path.isdir(run_dir) else None
    name = os.path.basename(os.path.normpath(run_dir))
    if eps0 is not None and segs_by_run and name in segs_by_run:
        return check_run_by_name(run_dir, eps0, segs_by_run[name])
    # 古いログ（run= のない setup の行）：フォルダの時刻の窓で 1 本目を探す
    m = RE_RUN.search(name)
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
    ap.add_argument("runs", nargs="+", help="collect_data・estimate_demo の実行フォルダ（run_*）か、test_episode の記録の CSV")
    ap.add_argument("--log", nargs="+", default=None, help="Unity の Editor.log（既定は Windows 側の Editor-prev.log・Editor.log）")
    ap.add_argument("--csv", default=None, help="結果を CSV に書く（実行フォルダの外に置く）")
    a = ap.parse_args()

    logs = a.log or default_logs()
    if not logs:
        sys.exit("Editor.log が見つかりません。--log で指定してください")
    segs_by_rid = {}    # 古いログ（run= なし）の setup の行
    segs_by_run = {}    # run= のある setup の行（ログの順）
    for p in logs:
        for s in parse_log(p):
            if s["run"] is not None:
                segs_by_run.setdefault(s["run"], []).append(s)
                continue
            if s["rid"] in segs_by_rid:   # 同じ request_id の setup の再送は Unity が無視するので、ふつうは 1 回
                segs_by_rid[s["rid"]]["trips"] += s["trips"]
                segs_by_rid[s["rid"]]["stats"] += s["stats"]
            else:
                segs_by_rid[s["rid"]] = s
    print(f"ログ: {', '.join(logs)}（setup の行：run つき {sum(map(len, segs_by_run.values()))} 件・{len(segs_by_run)} 実行、"
          f"run なし {len(segs_by_rid)} 件）")

    all_rows, bad = [], 0
    for run in a.runs:
        rows, err = check_run(run, segs_by_rid, segs_by_run)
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
