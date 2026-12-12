#!/bin/bash
# T62：確定した作業（深さ 12 cm）で、既知とした量の点を集める（ρ ±100 kg/m³・地山の元の締固めの程度 ±0.03、各 6 本）
#   基準は T61 の 15 本を使う（集め直さない）。走らせ方は run_t61.sh と同じ。
# 使い方：bash analysis/design/run_t62.sh   （コンテナ内。Endpoint を起動し、Unity を Play しておく）
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
OUT=data/design/t62
mkdir -p $OUT
wait_ready() { until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done; }
run() {  # run <run-name> <num> <seed> <episodes...>
  local name=$1 num=$2 seed=$3; shift 3
  wait_ready
  ros2 run bull_ope collect_data --episodes "$@" --num $num --seed $seed --out $OUT --run-name $name > $OUT/collect_$name.log 2>&1 || echo "FAIL $name"
  echo "done $name $(date)"
}
echo "start t62 $(date)"
run t62_d12_rho 6 640 ex_design_d12_rho_m100 ex_design_d12_rho_p100
run t62_d12_k 6 641 ex_design_d12_k_m0p03 ex_design_d12_k_p0p03
