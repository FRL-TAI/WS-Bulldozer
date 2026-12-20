"""パッケージ全体の設定値。環境に合わせてここを書き換える。"""
import os

# ---------------- トピック ----------------
NS = "/d37pxi_24"
TOPIC_BLADE_STATE = f"{NS}/blade_state"        # BladeStatePublisher.cs（排土板の値。sim_time・力・刃先・幅・角度）
TOPIC_EARTHMOVING_TRUTH = "/sim/earthmoving_truth"  # EarthmovingTruthPublisher.cs（SimTruth。推定器に効きそうなマクロな量 7 個。T83b7）。
                                                   # T83b8 から blade_state と sim_time で突き合わせて 1 行にする（記録の基準）
# earthmoving_truth の値の名前（sim_time を除く 6 個。ep*.csv の列。T83b8）
EARTHMOVING_NAMES = ("wedge_mass", "front_flow_mass", "inner_fill_ratio",
                     "pile_static_mass", "pile_flow_mass", "cut_volume_step")
# /sim/debug/soil_truth（72 個）は T83b8 段2 から購読しない（decisions/2026-12-20_debug_soil_truthをT83cの前に消しh0をterrain_truthから求める.md）
# 深さ制御の基準 h0 と、(i) の入力の地形 3 成分の出どころ（config.json に残す。T83b8 段2 より前の記録は
# h0 = soil_truth の ground_ahead、地形 3 成分 = soil_truth の vis_net_pos・vis_net_neg・pile_volume_vis_wide）
H0_SOURCE = "terrain_truth"        # 格子の elevation を刃先の前 0.5 m で双一次補間（ground_ahead より 0.46 mm 低い。T83b8 段1）
TERRAIN3_SOURCE = "terrain_truth"  # 格子の elevation − elevation_initial（setup の後）を Unity の PileVolume と同じ範囲で足す（暫定）
TOPIC_TERRAIN_TRUTH = "/sim/terrain_truth"     # TerrainFieldPublisher.cs（地形の高さの格子の真値 grid_map_msgs/GridMap。world 固定。T83b6 で /d37pxi_24/soil_state として作り、名前を替えた）
TOPIC_JOINT_STATES = f"{NS}/joint_states"
TOPIC_POSE = f"{NS}/global_pose"
TOPIC_IMU = f"{NS}/upper_body_rot"           # ImuPublisher.cs（加速度だけ記録する）
TOPIC_MAIN_PRESSURE = f"{NS}/main_fluid_pressure"   # BulldozerMainFluidPressurePublisher.cs
# main_fluid_pressure の配列の順の名前（記録の列名）。各シリンダの [押す側, 引く側] で、力の向きと逆の側は 0
MAIN_PRESSURE_NAMES = ("lift_up_main_pressure", "lift_down_main_pressure",
                       "tilt_forward_main_pressure", "tilt_back_main_pressure",
                       "angle_right_main_pressure", "angle_left_main_pressure")
TOPIC_CMD_VEL = f"{NS}/cmd_vel"
TOPIC_BLADE_CMD = f"{NS}/blade_cmd"
TOPIC_EPISODE_CMD = "/sim/episode_cmd"          # SimEpisodeManager.cs が受信
TOPIC_EPISODE_STATUS = "/sim/episode_status"    # SimEpisodeManager.cs が送信

# ---------------- 地形の格子の記録（T83b6） ----------------
# /sim/terrain_truth（地形の高さの格子）をエピソードごとに <名前>_terrain.npz へ記録するときの間引きの周期 [s]
# （シミュレーション時刻）。0 なら届いたものをすべて記録する。環境変数 SOIL_TERRAIN_RECORD_PERIOD で上書きできる
TERRAIN_RECORD_PERIOD = float(os.environ.get("SOIL_TERRAIN_RECORD_PERIOD", "0.5"))

# ---------------- 保存先 ----------------
# 環境変数 SOIL_DATA_DIR で上書きできる。既定はワークスペース直下の data/（git 管理外）
DATA_DIR = os.environ.get(
    "SOIL_DATA_DIR", "/workspaces/ws-bulldozer/data")
# AGX 2.42 の出力の既定の置き場所（agx-2.42 ブランチ）。2.37 の記録・モデル（DATA_DIR の直下）と混ぜない。
# 読み込み（2.37 のモデルなど）は DATA_DIR から行う。環境変数 SOIL_OUT_DIR で上書きできる
# （notes decisions/2026-12-16_AGXを2.42に上げて検証・データ・モデルを作り直す.md）
OUT_DIR = os.environ.get("SOIL_OUT_DIR", os.path.join(DATA_DIR, "agx242"))

# ---------------- 排土板の制御 ----------------
LIFT_JOINT = "lift_joint"
LIFT_SIGN = -1         # `test_episode --calibrate` の結果に合わせて 1 か -1 にする
LIFT_KP = 3.0          # 刃先高さの P 制御ゲイン
LIFT_VMAX = 0.1        # lift_joint に送る速度指令の上限
CONTROL_PERIOD = 0.05  # 制御周期 [s]（シミュレーション時刻）
VELOCITY_SOURCE = "twist"  # 速度（vx〜v_lateral）の出どころ。global_pose の twist（T83b4。それより前の記録は位置の差分）
TWIST_ZERO_TIMEOUT = 0.5  # 走行の指令が 0 でないのに twist がこの時間 [s]（シミュレーション時刻）すべて 0 なら、古い Unity とみなして止める

# ---------------- エピソードの進行 ----------------
SETUP_TIMEOUT = 30.0     # Unity から設定完了の応答を待つ時間 [s]（実時間）
SETTLE_TIME = 2.0        # 地形リセット後に待つ時間 [s]
LOWER_TIMEOUT = 5.0      # 排土板を初期深さまで下げる時間の上限 [s]
LOWER_TOLERANCE = 0.01   # 下げ終わりとみなす刃先高さの誤差 [m]
RAISE_HEIGHT = 0.3       # 走行後に排土板を上げる高さ（元の地面から）[m]
RAISE_TIME = 3.0

# ---------------- 土質 ----------------
# Unity の ApplySoil は maxDensity を MAX_DENSITY_PER_DENSITY × ρ にする（SimEpisodeManager.MaxDensityPerDensity と同じ値）。
# 締固めの程度の上限はどの ρ でも この値（dirt_1 の 2000/1474 ≈ 1.357）。固定のパラメータ（notes decisions/2026-11-17_maxDensityをρに比例させる.md）
MAX_DENSITY_PER_DENSITY = 2000.0 / 1474.0

# ---------------- 派生量の計算 ----------------
TRACK_JOINTS = ("right_track", "left_track")
SPROCKET_RADIUS = 0.352  # 起動輪の半径 [m]（T55 で確認）。スリップ率 slip_ratio の計算に使う

# ---------------- シーンの読み込み直し ----------------
RELOAD_TIMEOUT = 60.0    # シーンの読み込み直しを待つ時間の上限 [s]（実時間）
RELOAD_SETTLE = 1.0      # 読み込み直しの後、設定を送る前に待つ時間 [s]（AGX の初期化を待つ）

# ---------------- Unity とのつなぎ直し（T83b9。notes decisions/2026-12-21_Endpointとrequest_idの直し方.md） ----------------
# どちらも「戻らないとき」の打ち切りで、待ってから進むための時間ではない。
RESUME_TIMEOUT = 60.0    # つながりの時間切れ（ConnectionTimeout）の後、/sim/episode_status がまた届くのを待つ上限 [s]（実時間）。
                         # 届いたらすぐにそのエピソードを 1 回だけやり直す（collect_data の E3）
SIM_STALL_TIMEOUT = 15.0 # sleep_sim の間、シミュレーション時刻がこの時間 [s]（実時間）進まなければ ConnectionTimeout にする

# ---------------- 安全範囲 ----------------
# 走行中に開始位置からこの距離 [m] を超えたら、機体を止めてそのエピソードを中止する。
# 「開始位置からフィールドの一番近い端までの距離」より小さくする。None で確認しない
SAFE_RADIUS = 20.0

# ---------------- 安全のための制限 ----------------
DEPTH_MIN = -0.5          # 目標深さの下限 [m]（負は地面より上。排土板を 0.5 m より高く上げない）
DEPTH_MAX = 0.20          # 目標深さの上限 [m]。これより深い指示は DEPTH_MAX に置き換える
MAX_TILT_DEG = 20.0       # 開始時からのピッチ・ロールの変化の上限 [deg]。超えたら止める
MAX_ACTUAL_DEPTH = 0.35   # 実際の切削深さの上限 [m]。超えたら止める（転倒の兆候）