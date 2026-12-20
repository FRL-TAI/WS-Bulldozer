# スクリプトの使い方
[← bull_ope のドキュメントの入口](README.md)

ROS2 のコマンドとして使えるスクリプトは次の2つ。本番の収集の `run_production.sh` は [README の 2.2](README.md#22-スクリプトの実行方法)、検証の道具は [検証のドキュメント](validation/README.md) を参照。

| コマンド | 用途 |
| --- | --- |
| `ros2 run bull_ope test_episode` | 1つのエピソードを1回試走し、記録したデータを点検する。排土板の向きの較正にも使う |
| `ros2 run bull_ope collect_data` | 複数のエピソードを順に実行し、データを集める |
| `bash src/bull_ope/scripts/run_endpoint.sh` | ROS-TCP-Endpoint を起動し、落ちたら起動し直す（ROS2 のコマンドではなく、シェルのスクリプト） |

**事前の準備（どちらも共通）**

```
cd /workspaces/ws-bulldozer
colcon build --packages-select bull_ope --symlink-install   # 初回、または新しいファイルを追加したとき
source install/setup.bash
```

1. ROS-TCP-Endpoint を起動する（`bash src/bull_ope/scripts/run_endpoint.sh /tmp/endpoint.log`。下の 3）。
2. Unity で `FlatTerrainScene` を開いて Play する。
3. 次のトピックが届いていることを確かめる（届いていなければ、スクリプトが「受信待ち」と表示して待ち続ける）。

    ```
    ros2 topic echo /sim/episode_status --once
    ros2 topic echo /d37pxi_24/blade_state --once
    ros2 topic echo /sim/earthmoving_truth --once
    ros2 topic hz /sim/terrain_truth         # 地形の格子（約 10 Hz、シミュレーション時刻）
    ```


## 1. test_episode：試走と点検
```
ros2 run bull_ope test_episode [エピソード名] [オプション]
```

| オプション | 既定値 | 内容 |
| --- | --- | --- |
| `--list` | — | 使えるエピソードの一覧を表示して終了する |
| `--calibrate` | — | 排土板の上げ下げの向きを確かめる（`lift_joint` に +0.05 を 2 秒送り、刃先の高さの変化と、`LIFT_SIGN` に設定すべき値を表示する） |
| `--seed` | 0 | 乱数のシード（土質・操作のパラメータが決まる） |
| `--c`、`--phi`、`--rho` | 乱数 | 粘着力 [Pa]、内部摩擦角 [deg]、密度 [kg/m³]。指定しなかったものは `--seed` から決まる乱数 |
| `--swell` | Unity 側の値 | 膨張率 [−] |
| `--ke`、`--ne` | Unity 側の値 | 硬化の係数 KE、指数 NE [−] |
| `--no-record` | — | CSV に記録しない |
| `--out` | `<DATA_DIR>/test` | 保存先 |

**使用例**

```
ros2 run bull_ope test_episode --list
ros2 run bull_ope test_episode --calibrate                              # 初回に一度（LIFT_SIGN の確認）
ros2 run bull_ope test_episode dataset_flat_cut --seed 0
ros2 run bull_ope test_episode dataset_flat_cut --c 30000 --phi 50 --rho 1900   # 最も重い土で試す
ros2 run bull_ope test_episode val_constant_depth --out data/validation/gate3/kp3
```

**走行中の表示**（0.5 秒ごと）

```
t=  3.5s  dist= 1.62m  v=0.48m/s  depth=  7.9cm (目標   8.0)  Fx= -12.35kN  Fz= -10.10kN
```

**終了後の点検**

正常に終わった場合、記録した CSV を読み込み、行数（全体と走行中）、記録の周期（平均と最大。50 Hz なら 20 ms）、主な列と「未取得（すべて NaN）」「一定」と判定された列の欠損数・最小・平均・最大、走行中の切削深さの平均と標準偏差を表示する。統計は走行中（`phase == "running"`）の行で計算する。

エラー（`InvalidCommand`、`SafetyStop`、エピソードの例外など）で止まった場合は、トレースバックを表示して終了コード 1 で終わる。CSV はそこまでの分が保存されるので、`analysis/validation/check_recording.py` で点検できる。

setup の指令の実行の名前（`run_name`）は `test_<記録のファイル名>`（例 `test_20261221_120000_stress_short`）。見張りの作動は、記録の CSV を `analysis/validation/check_watchdog.py` に渡して確かめる（下の 2 の「収集の後の点検」）。


## 2. collect_data：収集
```
ros2 run bull_ope collect_data [オプション]
```

| オプション | 既定値 | 内容 |
| --- | --- | --- |
| `--list` | — | 使えるエピソードの一覧を表示して終了する |
| `--episodes` | `all` | 実行するエピソード名（スペース区切りで複数）。`all` は検証用も含むので、通常は名前を指定する |
| `--num` | 5 | エピソードの種類ごとの実行回数 |
| `--seed` | 0 | 実行計画全体の乱数のシード |
| `--sampling` | `lhs` | 土質の決め方。`lhs`：ラテン超方格法、`uniform`：各エピソードのシードからの一様乱数 |
| `--out` | `DATA_DIR` | 保存先 |
| `--run-name` | なし | 実行名（保存フォルダ名の末尾に付く） |

**使用例**

```
# 検証用：4種類を3回ずつ（関門2）
ros2 run bull_ope collect_data --episodes val_static val_air_run val_constant_depth val_depth_step \
    --num 3 --seed 0 --run-name gate2 --out data/validation/gate2

# 試験的な収集（関門7）
ros2 run bull_ope collect_data --episodes dataset_flat_cut --num 20 --seed 100 \
    --run-name pilot_cut --out data/pilot
```

**動作**

- 実行計画を作った後、エピソードの種類が偏らないよう順番を混ぜる。
- 各エピソードのシードは `--seed` から決まる乱数で割り当てる。同じ `--seed` と同じオプションなら、同じ計画が再現される。
- エピソードが1つ終わるごとに、`episodes.jsonl` に1行追記し、経過時間と残り時間の目安をログに出す。
- 失敗・スキップしても次のエピソードに進む（[episodes.md の 1.4](episodes.md#14-失敗スキップの扱い)）。
- 1エピソードには、走行時間に加えて約 10 秒（読み込み直し 約 1.2 秒、待ち時間、地面の高さの計測、排土板の上げ下げ）かかる。
- エラーが `--max-consecutive-errors`（既定 3）回続いたら止める（終了コード 2）。
- **Unity とのつながりの時間切れでは、つなぎ直しを見て 1 回だけやり直す**（T83b9 の E3）。
  - 対象は `ConnectionTimeout`：読み込み直しの完了（`boot_id` の変化）が `RELOAD_TIMEOUT`（60 s）で届かない、setup の応答が `SETUP_TIMEOUT`（30 s）で届かない、トピックが届かない、シミュレーション時刻が `SIM_STALL_TIMEOUT`（15 s、実時間）進まない。
  - setup の後にシーンが読み込み直された（`episode_status` の `boot_id` が変わった）ときも同じ扱い（`SceneReloaded`、`ConnectionTimeout` の子）。Unity の `RosConnectionWatchdog` が接続を作り直せずにシーンを読み込み直した場合など。走行の途中でも、制御周期ごとに安全の点検より先に見るので、開始位置に戻った機体を安全の点検で止めることはない。test_episode も同じく 1 回だけやり直す。
  - そのあと `/sim/episode_status` がまた届いたら（つなぎ直しが済んだら。`boot_id` が新しくても前のままでもよい）、すぐにそのエピソードをやり直す。`RESUME_TIMEOUT`（60 s）たっても届かなければ、失敗として数える。どちらの時間も戻らないときの打ち切りで、待ってから進むための時間ではない。
  - やり直した回数（`retries`）と届くまでの時間（`resume_wait_s`）を `episodes.jsonl` に書き、実行の最後に「E3 のやり直し」としてログに要約する。
- setup の指令に実行の名前（出力のフォルダ名）を入れる（R3。[README の 3.1](README.md#31-通信するトピック)）。エピソードごとに送った setup の番号を `episodes.jsonl` の `request_ids` に書く。前の実行から間をあけずに次の実行を始めてよい。

出力の内容は [output_data.md](output_data.md) を参照。

**収集の後の点検（見張りの作動）**

Unity の `CommandWatchdog` が指令を 0 にしたエピソードは status が ok のまま残るので、Editor.log と突き合わせて確かめる（WSL 上で）：

```
python3 analysis/validation/check_watchdog.py data/agx242/<…>/run_*            # collect_data・estimate_demo の実行フォルダ
python3 analysis/validation/check_watchdog.py data/agx242/test/<日時>_<名前>.csv  # test_episode の記録
```

NG（`TRIPPED` あり）・不明のエピソードは回し足す。Editor.log は Unity を起動し直すと Editor-prev.log に移り、その前は消えるので、次に Unity を起動し直す前に点検する。


## 3. run_endpoint.sh：Endpoint の起動
```
bash src/bull_ope/scripts/run_endpoint.sh [ログのファイル]   # コンテナの中で。既定のログは /tmp/endpoint.log
```

- ROS-TCP-Endpoint を起動し、終わったら（落ちた・kill された）すぐ起動し直す（T83b9 の E2）。起動と終了の行（`[run_endpoint] … 起動 n 回目`・`終了 code=…`）を、Endpoint の出力と同じログに書く。
- 止めるときは、このスクリプトに Ctrl-C（SIGINT）か SIGTERM を送る。Endpoint も止めてから終わる。
- `src/ROS-TCP-Endpoint` は FRL-TAI のフォーク（`frl-fixes`）で、元の 0.7.0 から次を直してある（T83b9 の E1。直した箇所には `[FRL]` のコメント）。
  - 登録し直しでは、古いノードを executor から外してから壊す（0.7.0 は逆の順で、`InvalidHandle` でプロセスが落ちることがあった）。
  - 同じトピック・同じ型・同じ設定の登録し直しでは、ノードを作り直さない（Unity はつなぎ直すたびにすべてを登録し直す）。
  - executor の `InvalidHandle` はログに出して回り続ける。
  - 受信の例外（`UnicodeDecodeError` など。Unity から届くバイトの区切りがずれたとき）では、その接続だけを閉じる。
- Unity 側は `RosConnectionWatchdog`（SimControl）が、つながらない・答えが返らない状態が 5 s 続くと接続を作り直す（U1）。
