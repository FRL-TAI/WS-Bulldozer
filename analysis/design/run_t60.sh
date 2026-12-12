#!/bin/bash
# T60：推定の作業の候補（深さ一定 6・9・12 cm、16 m）
# 使い方：run_t60.sh edge            範囲の端の土（hard・soft）を深さごとに各2本（手順2）
#         run_t60.sh full d6 d9 d12  通った深さで、基準 15・φ ±10° 各 15・c ±1.5 kPa 各 6（手順3）
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
OUT=data/design/t60
# blade_state が実際に届くまで待つ（送り手の数は前の Play のものが残るので使わない。docs/history.md §10）
until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done
echo "start $1 $(date)"
if [ "$1" = edge ]; then
  seed=600
  for d in d6 d9 d12; do
    ros2 run bull_ope collect_data --episodes ex_design_${d}_hard ex_design_${d}_soft --num 2 --seed $seed --out $OUT --run-name t60_edge_${d} > $OUT/collect_edge_${d}.log 2>&1 || echo "FAIL edge ${d}"
    seed=$((seed+1)); echo "done edge ${d} $(date)"
  done
  exit 0
fi
if [ "$1" = full ]; then
  shift; seed=610
  for d in "$@"; do
    ros2 run bull_ope collect_data --episodes ex_design_${d}_base ex_design_${d}_phi_m10 ex_design_${d}_phi_p10 --num 15 --seed $seed --out $OUT --run-name t60_${d}_bpp > $OUT/collect_${d}_bpp.log 2>&1 || echo "FAIL ${d} bpp"
    seed=$((seed+1))
    ros2 run bull_ope collect_data --episodes ex_design_${d}_c_m1p5 ex_design_${d}_c_p1p5 --num 6 --seed $seed --out $OUT --run-name t60_${d}_c > $OUT/collect_${d}_c.log 2>&1 || echo "FAIL ${d} c"
    seed=$((seed+1)); echo "done ${d} $(date)"
  done
fi
