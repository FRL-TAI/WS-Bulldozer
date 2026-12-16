#!/bin/bash
# T83a2：SoilParticleGrowthRate を 0.05 と 0.125 で比べる。dirt_1・ex_design_d12_base を 15 本（seed 830、T83a と同じ）。
#   値は Unity 側で地形のアセット（Assets/Common/TerrainProperties/TerrainProperties.asset）を一時的に変える（コミットしない）。
#   Unity の一時スクリプト TerrainMassProbe が地形の質量を %TEMP%/agx242_terrain_mass.csv に書くので、回し終えたら出力先に写す。
# 使い方：bash analysis/agx242/run_t83a2.sh gr005   （または gr0125。コンテナ内。Endpoint を起動し、Unity を Play しておく）
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
TAG=${1:?gr005 または gr0125}
OUT=data/agx242/t83/growth/$TAG
mkdir -p $OUT
until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done
echo "start t83a2 $TAG $(date)"
ros2 run bull_ope collect_data --episodes ex_design_d12_base --num 15 --seed 830 --out $OUT --run-name t83a2_$TAG > $OUT/collect_t83a2_$TAG.log 2>&1 || echo "FAIL t83a2 $TAG"
chown -R 1000:1000 data/agx242/t83/growth
echo "done t83a2 $TAG $(date)"
