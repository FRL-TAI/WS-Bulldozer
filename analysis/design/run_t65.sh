#!/bin/bash
# T65：lowering を飛ばす問題の修正（案A：runner、案B：Unity）の確かめ。深さ 12 cm で、起きやすい点（k_p0p03・rho_p100）を各 6 本集める。
# 使い方：bash analysis/design/run_t65.sh   （コンテナ内。Endpoint を起動し、Unity を Play しておく）
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
OUT=data/design/t65
mkdir -p $OUT
wait_ready() { until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done; }
run() {  # run <run-name> <num> <seed> <episodes...>
  local name=$1 num=$2 seed=$3; shift 3
  wait_ready
  ros2 run bull_ope collect_data --episodes "$@" --num $num --seed $seed --out $OUT --run-name $name > $OUT/collect_$name.log 2>&1 || echo "FAIL $name"
  echo "done $name $(date)"
}
echo "start t65 $(date)"
run t65_d12_check 6 660 ex_design_d12_k_p0p03 ex_design_d12_rho_p100
