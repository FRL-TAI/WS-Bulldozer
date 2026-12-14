#!/bin/bash
# T66：PINN の学習データの収集（確定した作業：地山の切削 12 cm・0.5 m/s、記録は 8.5 m まで）。
# decisions/2026-12-13_PINNの学習データの設計.md（notes）
#
# 使い方（コンテナの中。ROS-TCP-Endpoint を起動し、Unity を Play しておく）：
#   bash analysis/pinn/run_t66.sh check     # 確かめの 10 本（範囲の角 2 点 ＋ Sobol の最初の 8 点）→ data/pinn/t66/check/
#   bash analysis/pinn/run_t66.sh prod      # 本番の 300 本（1 本ずつ）→ data/pinn/t66/prod/
#   bash analysis/pinn/run_t66.sh fill      # 本番で足りない本数だけ回し足す（Unity が固まった・グリッドが届かなかった回）
#   bash analysis/pinn/run_t66.sh missing   # 足りない点の一覧を出すだけ
#   SET=t78 bash analysis/pinn/run_t66.sh prod|fill|missing   # T78：新しい範囲の組（data/pinn/t78/、エピソード ex_pinn_t78_*）
# 注意：ROS の setup.bash は未定義の変数を参照するので set -u は使わない。
source /opt/ros/humble/setup.bash
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
SET=${SET:-t66}
OUT=data/pinn/$SET
case "$SET" in t66) SEED0=6600 ;; t78) SEED0=7800 ;; *) echo "SET は t66 か t78"; exit 1 ;; esac
mkdir -p $OUT/check $OUT/prod
wait_ready() { until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done; }
collect() {  # collect <out> <run-name> <seed> <episodes...>
  local out=$1 name=$2 seed=$3; shift 3
  wait_ready
  ros2 run bull_ope collect_data --episodes "$@" --num 1 --seed $seed --out $out --run-name $name \
      --max-consecutive-errors 3 > $out/collect_$name.log 2>&1 || echo "FAIL $name（ログ：$out/collect_$name.log）"
  echo "done $name $(date)"
}
prod_names() { python3 -c "from bull_ope.episodes.sandbox import ex_pinn as P; print(' '.join('ex_pinn_$SET'+'_'+k for k,_,_ in P.points('$SET')))"; }
missing() {  # 本番で、status ok かつ高さのグリッドが届いた記録がない点の名前
  python3 - "$OUT/prod" "$SET" <<'PY'
import glob, json, os, sys
from bull_ope.episodes.sandbox import ex_pinn as P
SET = sys.argv[2]
have = set()
for f in glob.glob(os.path.join(sys.argv[1], "run_*", "episodes.jsonl")):
    for line in open(f, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("status") == "ok" and (r.get("heightgrid_rows") or 0) > 0 and r.get("heightgrid_final"):
            have.add(r["episode_name"])
print(" ".join(n for n in (f"ex_pinn_{SET}_" + k for k, _, _ in P.points(SET)) if n not in have))
PY
}

case "$1" in
  check)
    first8=$(prod_names | tr ' ' '\n' | head -8 | tr '\n' ' ')
    [ "$SET" = t66 ] && corners="ex_pinn_t66_corner_hard ex_pinn_t66_corner_soft"
    collect $OUT/check ${SET}_check $SEED0 $corners $first8 ;;
  prod)
    collect $OUT/prod ${SET}_prod $((SEED0 + 10)) $(prod_names) ;;
  fill)
    seed=$((SEED0 + 20))
    for k in 1 2 3; do
      m=$(missing)
      [ -z "$m" ] && break
      echo "回し足し $k：$(echo $m | wc -w) 本"
      seed=$((seed + 1))
      collect $OUT/prod ${SET}_fill$k $seed $m
    done
    m=$(missing); echo "足りない点：$(echo $m | wc -w) 本 $m" ;;
  missing)
    m=$(missing); echo "足りない点：$(echo $m | wc -w) 本 $m" ;;
  *) echo "使い方：[SET=t66|t78] bash analysis/pinn/run_t66.sh check|prod|fill|missing"; exit 1 ;;
esac
