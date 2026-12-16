#!/bin/bash
# T83a：AGX 2.42 で dirt_1・ex_design_d12_base を 15 本（T61 と同じ本数）。刃の力の 2.37 との違いの切り分けに使う。
#   T83b の「直す前」の基準にもなる。
# 使い方：bash analysis/agx242/run_t83a.sh   （コンテナ内。Endpoint を起動し、Unity を Play しておく）
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
OUT=data/agx242/t83/cause
mkdir -p $OUT
until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done
echo "start t83a $(date)"
ros2 run bull_ope collect_data --episodes ex_design_d12_base --num 15 --seed 830 --out $OUT --run-name t83a_d12_base > $OUT/collect_t83a_d12_base.log 2>&1 || echo "FAIL t83a"
echo "done t83a $(date)"
