#!/bin/bash
# T83b 段2：dirt_1・ex_design_d12_base を T83a と同じ条件（seed 830）で回す。
#   bash analysis/agx242/run_t83b.sh <出力名> <本数>   （コンテナ内。Endpoint を起動し、Unity を Play しておく）
#   例：run_t83b.sh fix_edge_check 1 / run_t83b.sh fix_edge 15 / run_t83b.sh fix_track 15
#   seed 830 で本数を変えても、i 本目の土・シードは T83a（t83/cause/、15 本）の i 本目と同じ。
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
NAME=${1:?出力名}; NUM=${2:?本数}
OUT=data/agx242/t83/$NAME
mkdir -p $OUT
until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done
echo "start t83b $NAME $(date)"
ros2 run bull_ope collect_data --episodes ex_design_d12_base --num $NUM --seed 830 --out $OUT --run-name t83b_$NAME > $OUT/collect_t83b_$NAME.log 2>&1 || echo "FAIL t83b $NAME"
echo "done t83b $NAME $(date)"
chown -R 1000:1000 $OUT
