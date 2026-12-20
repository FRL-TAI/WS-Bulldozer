# 設定（config.py）
[← bull_ope のドキュメントの入口](README.md)

`src/bull_ope/bull_ope/config.py` の設定値。`--symlink-install` でビルドしていれば、書き換えた後の再ビルドは不要。値を変えた理由がある設定には、その根拠（関門）を書いている。

## トピック
| 名前 | 値 | 内容 |
| --- | --- | --- |
| `NS` | `/d37pxi_24` | 機体のトピックの名前空間 |
| `TOPIC_BLADE_STATE` など | — | 各トピック名（[README の 3.1](README.md#31-通信するトピック)） |

## 保存先
| 名前 | 値 | 内容 |
| --- | --- | --- |
| `DATA_DIR` | `/workspaces/ws-bulldozer/data` | 保存先。環境変数 `SOIL_DATA_DIR` で上書きできる |
| `TERRAIN_RECORD_PERIOD` | 0.5 s | 地形の高さの格子（`*_terrain.npz`）を記録する間隔（シミュレーション時刻）。0 なら届いたもの（10 Hz）をすべて。環境変数 `SOIL_TERRAIN_RECORD_PERIOD` で変えられる（[README の 3.5](README.md#35-地形の高さの格子の記録_terrainnpz)、T83b6） |

## 排土板の制御
| 名前 | 値 | 内容 | 根拠 |
| --- | --- | --- | --- |
| `LIFT_JOINT` | `lift_joint` | 上げ下げを制御する関節 | — |
| `LIFT_SIGN` | −1 | 上げ下げの向き | `test_episode --calibrate` で確認 |
| `LIFT_KP` | 3.0 | 刃先の高さの P 制御のゲイン | 関門3：1.0 では深さが ±2〜5 cm 揺れた。3.0 で標準偏差が約 2 cm → 約 1 cm |
| `LIFT_VMAX` | 0.1 | `lift_joint` への速度指令の上限 | — |
| `CONTROL_PERIOD` | 0.05 s | 制御周期（シミュレーション時刻） | — |
| `VELOCITY_SOURCE` | `"twist"` | 速度（`vx`〜`v_lateral`）の出どころ。`config.json` に残し、T83b4 より前の記録（位置の差分、`VEL_WINDOW` 0.1 s）と区別する | T83b4：global_pose の twist を Unity 側で埋めた |
| `TWIST_ZERO_TIMEOUT` | 0.5 s | 走行の指令が 0 でないのに twist がこの時間（シミュレーション時刻）すべて 0 なら、古い Unity（twist を埋めない版）とみなし、次の走行の指令で止める | T83b4 |

## エピソードの進行
| 名前 | 値 | 内容 | 根拠 |
| --- | --- | --- | --- |
| `SETUP_TIMEOUT` | 30 s | Unity から `setup` の応答を待つ時間（実時間） | 関門1：10 秒では、接続の不具合で指令が十数秒届かないときに時間切れになった |
| `SETTLE_TIME` | 2 s | 設定の後、機体が落ち着くのを待つ時間 | — |
| `LOWER_TIMEOUT`、`LOWER_TOLERANCE` | 5 s、0.01 m | 排土板を下げる時間の上限と、下げ終わりとみなす誤差 | — |
| `RAISE_HEIGHT`、`RAISE_TIME` | 0.3 m、3 s | 走行後に排土板を上げる高さ（元の地面から）と時間 | 深く沈んだ状態からは 3 秒で上げきれないことがあるが、次のエピソードは読み込み直しから始まるので影響しない（関門1） |
| `RELOAD_TIMEOUT` | 60 s | シーンの読み込み直しを待つ時間の上限（実時間） | 読み込み直しは 1.1〜1.4 秒（関門1） |
| `RELOAD_SETTLE` | 1 s | 読み込み直しの後、設定を送る前に待つ時間（AGX の初期化を待つ） | — |

## 派生量の計算
| 名前 | 値 | 内容 |
| --- | --- | --- |
| `TRACK_JOINTS` | `right_track`、`left_track` | スリップ率の計算に使う関節 |
| `SPROCKET_RADIUS` | None | 起動輪の半径 [m]。設定するとスリップ率を計算する。関門5で v_forward ÷ 履帯の回転速度から約 0.352 m と求まったが、まだ設定していない |

## 安全
| 名前 | 値 | 内容 | 根拠 |
| --- | --- | --- | --- |
| `SAFE_RADIUS` | 20 m | 開始位置からこの距離を超えたら止める。「開始位置からフィールドの一番近い端までの距離」より小さくする。None で確かめない | 関門1（`stress_runaway`） |
| `DEPTH_MIN`、`DEPTH_MAX` | −0.5 m、0.20 m | 目標の深さの範囲。範囲外の指示は範囲に収める（負は地面より上） | 関門1（`stress_depth_limits`） |
| `MAX_TILT_DEG` | 20° | 開始時からのピッチ・ロールの変化の上限。超えたら止める | 関門1 |
| `MAX_ACTUAL_DEPTH` | 0.35 m | 実際の切削深さの上限。超えたら止める（転倒の兆候）。上げる区間では止めずに記録する | 関門1（`stress_heavy_push`）、関門7（`dataset_pile_push`） |
