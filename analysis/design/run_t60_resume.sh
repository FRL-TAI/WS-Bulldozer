#!/bin/bash
# T60：Unity が止まった後の続き（d6 の基準・φ ±10° を各 3 本足して 15 本に、d6 の c、d9 のすべて）
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
OUT=data/design/t60
wait_ready() { until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done; }
run() {  # run <run-name> <num> <seed> <episodes...>
  local name=$1 num=$2 seed=$3; shift 3
  wait_ready
  ros2 run bull_ope collect_data --episodes "$@" --num $num --seed $seed --out $OUT --run-name $name > $OUT/collect_$name.log 2>&1 || echo "FAIL $name"
  echo "done $name $(date)"
}
echo "start resume $(date)"
run t60_d6_bpp2 3 620 ex_design_d6_base ex_design_d6_phi_m10 ex_design_d6_phi_p10
run t60_d6_c 6 621 ex_design_d6_c_m1p5 ex_design_d6_c_p1p5
run t60_d9_bpp 15 622 ex_design_d9_base ex_design_d9_phi_m10 ex_design_d9_phi_p10
run t60_d9_c 6 623 ex_design_d9_c_m1p5 ex_design_d9_c_p1p5
