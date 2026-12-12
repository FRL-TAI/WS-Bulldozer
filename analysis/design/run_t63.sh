#!/bin/bash
# T63：確定した作業（深さ 12 cm）で、s ±0.06 を各 6 本集め、ρ ±100 kg/m³ を各 6 本回し足す
#   基準は T61 の 15 本、ρ の残りの各 6 本は T62 を使う。走らせ方は run_t62.sh と同じ（seed は T62 と変える）。
# 使い方：bash analysis/design/run_t63.sh   （コンテナ内。Endpoint を起動し、Unity を Play しておく）
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
OUT=data/design/t63
mkdir -p $OUT
wait_ready() { until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done; }
run() {  # run <run-name> <num> <seed> <episodes...>
  local name=$1 num=$2 seed=$3; shift 3
  wait_ready
  ros2 run bull_ope collect_data --episodes "$@" --num $num --seed $seed --out $OUT --run-name $name > $OUT/collect_$name.log 2>&1 || echo "FAIL $name"
  echo "done $name $(date)"
}
echo "start t63 $(date)"
run t63_d12_s 6 650 ex_design_d12_s_m0p06 ex_design_d12_s_p0p06
run t63_d12_rho 6 651 ex_design_d12_rho_m100 ex_design_d12_rho_p100
