# analysis：解析・点検のスクリプト

`bull_ope` が記録したデータ（`data/`）を解析・点検するスクリプト。ROS2 のパッケージとしてはインストールされないので、ビルドせずにワークスペース直下から `python3` や `bash` で実行する。

```
cd /workspaces/ws-bulldozer
python3 analysis/<フォルダ>/<スクリプト> --help
```

スクリプトは、使った場面ごとにフォルダを分けている。中身の共通化はしていない（関門ごとに書き、検証を終えたスクリプトのため）。新しいフェーズの解析は `analysis/phaseN/` に置く。

| フォルダ | 場面 |
| --- | --- |
| [production/](#production本番の収集の点検) | 本番の収集の点検（`src/bull_ope/scripts/run_production.sh` が使う） |
| [validation/](#validationデータ検証の関門17) | データ検証の関門1〜7 |
| [phase0/](#phase0フェーズ0締固め沈下較正曲線) | 卒研のフェーズ0（締固め・沈下・較正曲線） |
| [phase1/](#phase1フェーズ1同定可能性) | 卒研のフェーズ1（同定可能性） |
| `terrain/` | 地形の高さの格子（`*_terrain.npz`、T83b6）：`check_terrain_match.py`（今までの値との一致）・`plot_terrain_field.py`（棒・等高線の図）。格子の記録の点検は `validation/check_terrain.py` |


## production/：本番の収集の点検
| スクリプト | 用途 | 関門 |
| --- | --- | --- |
| `check_collection.py` | `collect_data` の1回分の出力フォルダを点検する（結果の内訳、開始位置のばらつき、ラベルと要求した土質の一致、行数・NaN）。`run_production.sh` が区切りごとに実行する | 1〜7、本番 |
| `check_dataset.py` | 学習データとしての使いやすさ（土質の広がり、関門5・6の関係）と、本番の収集の見積もりを出す。`run_production.sh` が区切りごとに実行する | 7、本番 |

`check_dataset.py` は `validation/check_sensitivity.py`（とそれが使う `validation/check_physics.py`）の関数を使う。`analysis/validation/` を `sys.path` に加えて読み込むので、フォルダの構成を変えるときは合わせて直す。


## validation/：データ検証の関門1〜7
各関門のレポートは [docs/bull_ope/validation/](../docs/bull_ope/validation/README.md)。

| スクリプト | 用途 | 関門 |
| --- | --- | --- |
| `run_stress_tests.sh` | 関門1の段階A〜D（`stress_*`）をまとめて実行し、点検まで行う。結果は `data/validation/stress/<実行日時>/` | 1 |
| `dryrun_stress.py` | Unity を使わずに、疑似の機体で各エピソードを `runner.py` に通し、例外の種類と記録の流れを確かめる | 1 |
| `check_recording.py` | 1つのエピソードの CSV が、きちんと記録されているかを確かめる（周期、時刻の逆戻り、NaN、一定の列、ラベル、進行状況の順番） | 1〜3、7 |
| `check_gate2.py` | 記録の健全さの追加の点検（列の構成、行数・メタ情報の一致、時刻の整合、トピックの更新） | 2〜7 |
| `check_units.py` | 単位・座標・符号の点検 | 3、7 |
| `inspect_depth.py` | 深さの追従・刃先と地面・記録の最初の状態の WARN を調べる | 3 |
| `check_timing.py` | トピックの間の時刻のずれと、指令から応答までの遅れを測る | 4、7 |
| `check_physics.py` | AGX の反力を、土の力学の式（FEE）や力のつり合いと比べる | 5 |
| `check_sensitivity.py` | `val_sens_*` の結果から、再現性（繰り返しのばらつき）と識別可能性（土質・速度を変えたときの変化）を比べる。`check_physics.py` の関数を使う | 6 |


## phase0/：フェーズ0（締固め・沈下・較正曲線）
締固めを、履帯で踏んだときの追加の沈下（地形の経路）から推定できるかを調べた。結論と経緯は notes の `docs/phase0.md`。入力は `test_episode` の CSV と、締固めの記録（`*_compaction.csv`、[docs/bull_ope/README.md の 3.3](../docs/bull_ope/README.md#33-締固めの記録_compactioncsv)）。記録は `data/phase0/` にまとめ、どの記録を図・表に使うかを `data/phase0/MANIFEST.md` に書いている（2026-11-17 に全実験を取り直した。計画は `RECOLLECT_PLAN.md`）。

| スクリプト | 用途 | 実験 |
| --- | --- | --- |
| `check_compaction.py` | 締固めの記録を読み、履帯による締固めの起き方（通過ごとの締固めの程度・沈下量、深さ方向・前後方向の分布）を要約する | 実験A（`ex_compaction_passes`） |
| `check_cut_bands.py` | 締固めの程度ごとの帯で切削抵抗を比べる（力の経路。締固めの推定には使わないと結論した） | 実験B1〜B3（`ex_compaction_bands`、`ex_compaction_then_cut`、`ex_compaction_patterns`、`ex_compaction_levels`） |
| `check_track_settlement.py` | 削った後の地面を履帯が踏んだときの追加の沈下と、その地面の締固めの程度の関係を調べる。`--out` でマスごとの値（`cells.csv`）を保存する | 実験B1・B3 の締固めの記録 |
| `calibrate_settlement.py` | `cells.csv` から、追加の沈下 → 締固めの程度の較正曲線を作り、記録ごとの交差検証で精度を評価する | 同上（関門0） |
| `run_phase0.sh` | フェーズ0 の全実験（50 エピソード）を `test_episode` で順に記録する。出力は `data/phase0/<実験名>/`、成否は `data/phase0/run_log.txt` | フェーズ0 の全実験 |
| `plot_figures.py` | `data/phase0/MANIFEST.md` の記録に上の4本を実行し、notes の `docs/phase0.md` の図1〜11 と本文の値の表（`data/phase0/figure_values.csv`）を作る | フェーズ0 の全実験 |

フェーズ0 の記録と図（コンテナの中で `install/setup.bash` を source して実行する。図は `data/phase0/figures/`。notes の `docs/figures/phase0/` にコピーして使う）：

```
bash analysis/phase0/run_phase0.sh                           # 全実験を記録（Unity の Play が必要）
python3 analysis/phase0/plot_figures.py                      # 解析 → 図1〜11 → figure_values.csv
python3 analysis/phase0/plot_figures.py --skip-analysis --only 6 7   # 解析の出力を使い回して図を選ぶ
```

各スクリプトを個別に実行するときのコマンドは `RECOLLECT_PLAN.md` の 4 にある。

## phase1/：フェーズ1（同定可能性）
基準の土質から1つのパラメータだけをずらしたシミュレーションから、ヤコビ行列とフィッシャー情報を求める。前提は notes の `docs/phase1.md`。記録は `ex_ident_flat_cut_*`（`collect_data` で集める。出力は `data/phase1/`）。

| スクリプト | 内容 | 使った場面 |
| --- | --- | --- |
| `check_pilot_phi.py` | φ だけの小さな試験（基準・φ ±5°・+2.5°）の解析。基準の雑音（Σ の係数）、Fx_sat の差と必要な回数、30 成分（−F_x・−F_z、0.625 m ごと）と段差の前の 20 成分のフィッシャー情報、線形性、関門6 との比較、貫入抵抗の段差が合計の力に残るか | φ の試験（T4） |
| `check_ident.py` | 同定可能性（力の経路）。φ・c・ρ の J の列（中心差分、範囲の幅で正規化）、χ² 検定と雑音の水増し、3×3 のフィッシャー情報行列と推定標準偏差の下限（範囲比）、グラム行列の条件数、線形性、φ の試験・関門6 との比較 | flat_cut の φ・c・ρ（T7・T8）、flat_piecewise・pile_push（T9） |
| `check_ident_combine.py` | 作業ごとのフィッシャー情報行列を足し合わせ、作業の組み合わせごとに φ・c・ρ の3つ同時の下限（そのまま／目安／ブートストラップ）と推定値の相関を出す。作業ごとの Σ・κ・白色化した J の列の cos も並べる | flat_cut・flat_piecewise・pile_push の組み合わせ（T9） |

```
ros2 run bull_ope collect_data --episodes ex_ident_flat_cut_base ex_ident_flat_cut_phi_m5 ex_ident_flat_cut_phi_p5 \
    ex_ident_flat_cut_phi_p2p5 --num 10 --sampling uniform --out data/phase1/pilot_phi --run-name pilot_phi
python3 analysis/phase1/check_pilot_phi.py data/phase1/pilot_phi/run_*_pilot_phi \
    --gate6 'data/validation/gate6/run_*' --report data/phase1/pilot_phi/check_pilot_phi.md
```

```
# flat_cut の φ・c・ρ（基準 15、φ ±10°・+5° 各 15、c ±1.5 kPa 各 6（参考に +3 kPa を 3）、ρ 3点 各 6）
python3 analysis/phase1/check_ident.py 'data/phase1/flat_cut/run_*' --pilot 'data/phase1/pilot_phi/run_*' \
    --gate6 'data/validation/gate6/run_*' --report data/phase1/flat_cut/check_ident.md
```

```
# flat_piecewise・pile_push は check_ident.py の --prefix・--bins（・--skip・--max-dev）で作業ごとに解析し、組み合わせは check_ident_combine.py で出す
# flat_piecewise の区切り 15 は、6→9 cm に変えた直後で落ち着くまでの 1.5 秒にまるごと入るので除く
python3 analysis/phase1/check_ident.py 'data/phase1/flat_piecewise/run_*' --prefix ex_ident_flat_piecewise_ --bins 1 22 --skip 15
python3 analysis/phase1/check_ident.py 'data/phase1/pile_push/run_*' --prefix ex_ident_pile_push_ --bins 1 22 --max-dev 0.10
python3 analysis/phase1/check_ident_combine.py --tasks flat_cut flat_piecewise pile_push --boot 1000 --report data/phase1/check_ident_combine.md
```

