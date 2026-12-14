#!/bin/bash
# T77：新しい範囲の 4 つの基準点で、T61 の 12 cm と同じ組み立て（基準 15・φ ±10° 各 15・c ±1.5 kPa 各 6）を集める
# 使い方：bash analysis/design/run_t77.sh [基準点...]   （コンテナ内。Endpoint を起動し、Unity を Play しておく）
#   基準点を省くと c2f30 c8f30 c8f40 c5f35 の順。
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
OUT=data/design/t77
mkdir -p $OUT
wait_ready() { until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done; }
run() {  # run <run-name> <num> <seed> <episodes...>
  local name=$1 num=$2 seed=$3; shift 3
  wait_ready
  ros2 run bull_ope collect_data --episodes "$@" --num $num --seed $seed --out $OUT --run-name $name > $OUT/collect_$name.log 2>&1 || echo "FAIL $name"
  echo "done $name $(date)"
}
REFS=${@:-c2f30 c8f30 c8f40 c5f35}
seed=770
echo "start t77 $(date)"
for r in $REFS; do
  E=ex_design_d12_${r}
  run t77_${r}_bpp 15 $seed ${E}_base ${E}_phi_m10 ${E}_phi_p10
  run t77_${r}_c 6 $((seed + 1)) ${E}_c_m1p5 ${E}_c_p1p5
  seed=$((seed + 2))
done
echo "end t77 $(date)"
