#!/bin/bash
# T83b8 段1：terrain_truth の格子から作った h0_grid・地形 3 成分を、今の値と並べるための記録。
#   bash analysis/agx242/run_t83b8.sh   （コンテナ内。Endpoint を起動し、Unity を Play しておく）
#   出力：data/agx242/t83/h0_grid/{base, c0f25, c0f45, c10f25, c10f45, pile_push}
#   - base：dirt_1・ex_design_d12_base を 15 本（seed 830。T83a・T83b 段2 と同じ土・シード）
#   - 範囲の端の土：c 0・10 kPa × φ 25・45°（ρ 1474）を各 3 本（test_episode、seed 0〜2）
#   - pile_push：ex_ident_pile_push_base を 1 本（setup で山を積む例）
#   実行と実行の始まりは 120 s 以上あける（docs/history.md §3.4）。
#   途中で止まったときの続き：BASE_NUM・BASE_SEED で base の本数とシードを変える（0 なら base を回さない）。
#   1 回目は 8 本目の後に Endpoint が落ちたので、続きは BASE_NUM=7 BASE_SEED=831 で回した。
source /workspaces/ws-bulldozer/install/setup.bash
cd /workspaces/ws-bulldozer
ROOT=data/agx242/t83/h0_grid
mkdir -p $ROOT
until timeout 5 ros2 topic echo --once /d37pxi_24/blade_state >/dev/null 2>&1; do sleep 10; done
LAST=0
gap() {  # 前の実行の始まりから 120 s 以上あける
  local now=$(date +%s); local w=$((LAST + 125 - now)); [ $w -gt 0 ] && sleep $w; LAST=$(date +%s)
}
BASE_NUM=${BASE_NUM:-15}; BASE_SEED=${BASE_SEED:-830}
if [ "$BASE_NUM" -gt 0 ]; then
  gap
  echo "start base $BASE_NUM seed $BASE_SEED $(date)"
  mkdir -p $ROOT/base
  ros2 run bull_ope collect_data --episodes ex_design_d12_base --num $BASE_NUM --seed $BASE_SEED --out $ROOT/base \
    --run-name t83b8_base_s$BASE_SEED > $ROOT/base/collect_s$BASE_SEED.log 2>&1 || echo "FAIL base"
fi
for c in 0 10; do for f in 25 45; do
  name=c${c}f${f}; mkdir -p $ROOT/$name
  for s in 0 1 2; do
    gap
    echo "start $name seed $s $(date)"
    ros2 run bull_ope test_episode ex_design_d12_base --seed $s --c $((c * 1000)) --phi $f --rho 1474 --out $ROOT/$name \
      > $ROOT/$name/test_s$s.log 2>&1 || echo "FAIL $name $s"
  done
done; done
gap
echo "start pile_push $(date)"
mkdir -p $ROOT/pile_push
ros2 run bull_ope test_episode ex_ident_pile_push_base --seed 0 --out $ROOT/pile_push > $ROOT/pile_push/test.log 2>&1 || echo "FAIL pile_push"
echo "done $(date)"
chown -R 1000:1000 $ROOT
