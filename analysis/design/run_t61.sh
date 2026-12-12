#!/bin/bash
# T61：深さ 12 cm を T60 と同じ点で集める（基準 15・φ ±10° 各 15・c ±1.5 kPa 各 6）
#   手順1 で、範囲の端の土（T60 の記録）の 9.375 m までの深さのずれが基準を満たしたため。
# 使い方：bash analysis/design/run_t61.sh   （コンテナ内。Endpoint を起動し、Unity を Play しておく）
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
OUT=data/design/t61
mkdir -p $OUT
wait_ready() { until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done; }
run() {  # run <run-name> <num> <seed> <episodes...>
  local name=$1 num=$2 seed=$3; shift 3
  wait_ready
  ros2 run bull_ope collect_data --episodes "$@" --num $num --seed $seed --out $OUT --run-name $name > $OUT/collect_$name.log 2>&1 || echo "FAIL $name"
  echo "done $name $(date)"
}
echo "start t61 $(date)"
run t61_d12_bpp 15 630 ex_design_d12_base ex_design_d12_phi_m10 ex_design_d12_phi_p10
run t61_d12_c 6 631 ex_design_d12_c_m1p5 ex_design_d12_c_p1p5
