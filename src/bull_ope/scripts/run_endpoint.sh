#!/usr/bin/env bash
# ROS-TCP-Endpoint を起動し、終わったらすぐ起動し直す（E2。notes の decisions/2026-12-21_Endpointとrequest_idの直し方.md）。
#
# 使い方（コンテナの中で）：
#   bash /workspaces/ws-bulldozer/src/bull_ope/scripts/run_endpoint.sh [ログのファイル]
#   既定のログは /tmp/endpoint.log。Endpoint の出力と、起動・終了の行（[run_endpoint] で始まる）を同じファイルに書く。
# 止め方：このスクリプトに Ctrl-C（SIGINT）か SIGTERM を送る。Endpoint も止めてから終わる。
#   Endpoint の python のプロセスだけを kill すると、起動し直す（落ちたときと同じ動き）。
#
# 起動し直すまでの 0.5 s は、起動に失敗し続けたときに CPU を使い切らないためのもので、待ちの運用ではない。
# （source のスクリプトが未定義の変数を使うので set -u は使わない。docs/history.md の運用上の注意）

LOG="${1:-/tmp/endpoint.log}"
WS=/workspaces/ws-bulldozer
source /opt/ros/humble/setup.bash
source "$WS/install/setup.bash"

child=""
stopping=0
on_stop() {
    stopping=1
    echo "[run_endpoint] $(date '+%F %T') 止める指示を受けました" >> "$LOG"
    if [ -n "$child" ]; then
        kill -INT "$child" 2>/dev/null
        wait "$child" 2>/dev/null
    fi
    exit 0
}
trap on_stop INT TERM

n=0
while [ "$stopping" -eq 0 ]; do
    n=$((n + 1))
    echo "[run_endpoint] $(date '+%F %T') 起動 ${n} 回目" | tee -a "$LOG"
    # ros2 run を挟まずに直接起動し、kill の相手（$child）を Endpoint の python のプロセスにする
    python3 "$WS/install/ros_tcp_endpoint/lib/ros_tcp_endpoint/default_server_endpoint" \
        --ros-args -p ROS_IP:=0.0.0.0 >> "$LOG" 2>&1 &
    child=$!
    wait "$child"
    rc=$?
    child=""
    [ "$stopping" -eq 1 ] && break
    echo "[run_endpoint] $(date '+%F %T') 終了 code=${rc}（${n} 回目）。起動し直します" | tee -a "$LOG"
    sleep 0.5
done
