# レビュー報告書: 検出一覧の「検査」ボタン（未ラベル検出のオフライン自動判定と印付き検出の確認・削除）

- 作成日: 2026-12-04
- 対象プロジェクト: meteo
- 要件トレーサビリティ: ユーザー要件（2026-12-04）「検査ボタンで未ラベルの検出クリップをまとめて検査し、流星らしくないものに『自動判定：流星でないかも』の印を付ける」、オープンクエスチョン Q1〜Q10 のユーザー回答（2026-12-04）
- 関連実装仕様書: `documents/specs/2026-12-04-detection-inspection-button.md`
- 関連設計書: `documents/designs/2026-12-04-detection-inspection-button.md`
- 関連Issue / PR: なし（未コミット）
- レビュー回数: 第1回

## レビュー対象

作業ツリーの未コミット変更（HEAD = 0371200）。

- 新規: `dashboard_inspection.py`、`tests/test_dashboard_inspection.py`、`scripts/analyze_track_features.py`（判定の出どころとして確認）
- 修正: `detection_store.py`、`dashboard_routes.py`、`dashboard.py`、`dashboard_templates.py`
- テスト修正: `tests/test_detection_store.py`、`tests/test_dashboard_routes.py`、`tests/test_dashboard_app.py`、`tests/test_dashboard_templates.py`
- ドキュメント: `documents/API_REFERENCE.md`、`DETECTION_STORE.md`、`ARCHITECTURE.md`、`OPERATIONS_GUIDE.md`、`SECURITY.md`
- 対象外: `documents/IP_CHANGE_GUIDE.md`、`documents/index.md`（無関係の staged 変更）。既存の一括削除まわりの不具合（別ブランチで修正中）

本番 greeng4 にはアクセスしていない。

## 実施した確認

| # | 確認 | 方法 | 結果 |
|---|---|---|---|
| 1 | 全テスト | ダッシュボードイメージで `pytest -q -p no:cacheprovider` | 369 passed, 3 failed |
| 2 | 既存の失敗3件の帰属 | HEAD を `git archive` で取り出し、同じイメージで3ファイルを実行 | HEAD でも go2rtc・config の2件が失敗。mask の1件は HEAD では通る |
| 3 | mask テストの失敗原因 | 作業ツリーで `-v /src/masks`（空の匿名ボリュームで `masks/` を隠す）を付けて全テスト | 370 passed, 2 failed。未追跡の `masks/` が原因という説明は正しい |
| 4 | 新テストの skip | `pytest -rs tests/test_dashboard_inspection.py`（コンテナ・ホスト） | 26 passed、skip なし |
| 5 | flake8 | 変更・追加した Python ファイルと `scripts/analyze_track_features.py` | 指摘なし |
| 6 | bandit | コンテナで CI と同じオプション（`--skip B104,B310,B324,B603,B607,B608 --severity-level medium --confidence-level medium`）を変更ファイルと `scripts/analyze_track_features.py` に実行 | No issues identified |
| 7 | 移植の同一性 | `scripts/analyze_track_features.py` の `read_frames` / `blobs_per_frame` / `segment_clean_coverage` と並べて読んだ | 式・順序・型は同じ。違いは `CAP_FFMPEG` と `N_THREADS=1` の指定、`del`、`width` の退避だけ |
| 8 | amd64 でのデコード差 | `docker run --platform linux/amd64 python:3.11-slim-bookworm` に `requirements-docker.txt` を入れ、developer の照合スクリプトを73件に実行 | 下記「指摘 中-3」 |
| 9 | 既存 DB への初回アクセス | developer が作業用に置いた `detections.db`（25,285 行、`detection_inspections` なし）の複製に、新コードの Flask テストクライアントで `/detections` → `/inspection/status` | 下記「合格項目」。この DB が greeng4 の複製かどうかは確認できなかった（`deleted_detections` テーブルを含み、実運用の DB に見える） |
| 10 | 選択の扱い（設計 9.6 の (1)〜(3) ほか） | `render_dashboard_html` の出力を Playwright（Chromium）で開き、API を `page.route` で差し替えて操作 | 下記「合格項目」と「指摘 中-1」 |
| 11 | メモリ | コンテナで `ru_maxrss` を測定（手元の実クリップ 107 本の最長と、合成した 2560x1440・240 フレーム） | 下記「指摘 中-2」 |
| 12 | 応答性・nice | 検査スレッドで `os.nice(19)` → `inspect_clip`、別スレッドで 5ms の `sleep` を回して最大の間隔を記録 | メインスレッドは nice 0、検査スレッドは 19。間隔の最大は 6.5ms（104 フレーム）、10.3ms（240 フレーム） |
| 13 | `in_detection_window()` の重さ | 20 回の平均 | 0.16ms |

手元のイメージ（`meteo-dashboard`）は arm64、ホストは Apple M2。検証用スクリプトはセッションの一時領域に置き、リポジトリには入れていない。

## 合格項目

**本番での安全性**
- 二重起動の防止: `start()` は `_lock` の中で `_thread.is_alive()` を見てからスレッドを作る。ダッシュボードは `app.run(threaded=True)` の単一プロセスなので、モジュール変数のロックで足りる。テスト `test_second_start_while_running_is_refused` で確認済み。
- 夜間停止:
  - ダッシュボードのサービスにも `ENABLE_TIME_WINDOW` / `LATITUDE` / `LONGITUDE` / `TIMEZONE` が渡る（`generate_compose.py:301-304`）。値は検出コンテナと同じ設定から取る。
  - 判定は検出器（`meteor_detector_rtsp_web.py:635-638`）と同じ環境変数・既定値・関数（`astro_utils.is_detection_active`、日没〜翌日の日出）。
  - 開始前（ハンドラ）と各件の前（ワーカー）の2か所で確かめる。止まるまでの遅れは処理中の1件分だけ。
- os.nice(19) はスレッド単位で効き、Flask のスレッドには及ばない（実測）。検査中も別スレッドの停止は最大 10ms 程度で、GIL によってダッシュボードの応答が止まる様子はない。
- ワーカーの例外: 1件ごとの `try` で `error` として保存して次へ進む。`finally` で `running=False` に戻すので、ワーカーが落ちても次の開始はできる。

**削除の安全性（同じタブでの操作）**

Playwright で次を確かめた。
- (1) 通常表示で選んでからモードに入ると、選択は空になり「選択した 0 件を削除」になる。そのまま削除しても DELETE は送られない。
- (2) モードで全選択（3件）した後に1件を「流星」にすると、選択は2件になり、ボタンも「2 件」になる。削除で送られる DELETE はその2件だけ。
- (3) モードで全選択してから「通常表示に戻る」を押すと、選択は空になる。削除しても DELETE は送られない。
- カレンダーの日付を押すとモードを抜け、選択も外れる。
- `selKey`（`${camera}::${id}`）は、`updateDetectionLabel` で外すキーと同じ形。

**セキュリティ**
- DB 由来のパス:
  - `(DETECTIONS_DIR.resolve() / clip_path).resolve()` が配下に無ければ開かない。絶対パス・`..`・シンボリックリンクはどれも `resolve()` 後の判定で弾く。
  - 空の `clip_path` は `clip_missing` になる。
  - テスト `test_bad_path_and_missing_clip` で確認済み。
- 新しいエンドポイントの入力:
  - `/inspection/start` はボディもクエリも読まない（テストで `{"path": "../../etc"}` を送っても無視されることを確認）。
  - `/inspection/status` も入力を取らない。
- XSS:
  - バッジ・件数・見出しは固定文言か数値だけ。
  - 見出しは `textContent` から `innerHTML` に変わったが、入るのは `dateLabel()`（`Number` に変換した値）と件数だけ。

**DB スキーマ**
- 既存 DB の複製に、新コードで初めてアクセスした結果:
  - `/detections` は 200 で 1,021 件を返した（`auto_suspect` はすべて false、未ラベル 881 件）。
  - `/inspection/status` の `pending` は 881。
  - `detection_inspections` が作られ、`integrity_check` は ok。
- `/detections` は `_refresh_detection_cache` で `init_db` を呼んでから `get_inspection_flags` を呼ぶ。そのため、テーブルが無い DB でも一覧は空にならない。
- 表示中に結果が保存されると（JSONL の変化なし）、次の `/detections` で `auto_suspect` が true になる。`/detections` はリクエストのたびに DB から作り直すため。
- 旧版に戻しても、`CREATE TABLE IF NOT EXISTS` で増えたテーブルが残るだけ。
- 人のラベルは DB の `label` 列だけにある。`detection_labels.json` はコードから参照されていない（grep で確認）。

**判定の移植**
- 移植部分の式・順序・型は参照スクリプトと同じ。
- コンテナ（arm64）で、移植版・スレッド数指定なし・スクリプトそのもの、の3通りが同じ値になったという developer の確認は、移植による違いではないことの根拠として妥当。

**テスト**
- 判定関数・`inspect_clip` の分岐・ワーカー（保存・件数・新しい順・例外・不正パス・二重起動・再検査しない・時間帯での停止）・DB 関数（旧スキーマへの追加・条件・上書きしない・label に触れない・再同期後も残る）・ハンドラ（200/409/500・時間帯）・ルート登録がある。どれも具体的な値を検証している。

**ドキュメント**
- API_REFERENCE・DETECTION_STORE・ARCHITECTURE・OPERATIONS_GUIDE・SECURITY の記述は、ステータスコード・ボディ・列・関数・選択の扱いの点で実装と一致している（下記の低指摘を除く）。

## 指摘事項

### [重大度: 中] 中-1 dashboard_templates.py:3662-3790（renderSelectedDetections）／3331（deleteSelected） 一覧から消えた検出が選択に残り、削除される

印付き一覧モードで全選択した後に、別の端末やタブでその中の1件を「流星」にした場合を試した。このタブで一覧を取り直すと（`applyDetectionData` による再描画）、その検出は一覧から消えるが、`selectedDetectionIds` には残る。

Playwright での実測（再描画は `updateDetections()` を直接呼んで起こした）:
- 全選択（a1・a2・a3）→ a2 を外部で `labeled=true` → 再取得
  - 表示されたチェックボックスは a1・a3 だけ。選択は a1・a2・a3 のまま。ボタンは「選択した 0 件を削除」で無効。
- 次に a1 のチェックを外す
  - ボタンは「選択した 2 件を削除」になる（画面でチェックが付いているのは a3 の1件だけ）。
- 削除を押す
  - `DELETE /detection/camera1/a2` と `/a3` が送られた。**流星とラベルした a2 がファイルごと消える。**

モード中に再描画が起きる経路をコードで確かめた結果:
- 起きる: 検査の完了時（`refreshInspectionStatus` → `updateDetections`）。モードを開いたまま別の検査が終わった場合。
- 起きうる: 検出時間帯のポーリングで `/detections_mtime` が変わった場合。DB ファイル本体の mtime は WAL のチェックポイントで変わるので、いつ起きるかは決まらない。
- 起きない: 昼間のポーリング（時間帯外は `/detections_mtime` を見ない）と、タブ復帰（`resumeDashboardActivity` は `pollDetections()` を呼ぶだけで、昼間は取り直さない）。モード内では、個別削除ボタンと一括削除ボタンは出ない。

設計 6.4 は「モードで消えるのは印付き未ラベルのうちチェックが付いたものだけになる」としており、OPERATIONS_GUIDE の手順 5 もそれを前提にしている。同じタブでラベルを変えた場合は塞がれているが、再描画の経路は塞がれていない。

- 中にした理由: 別の端末・タブでのラベル変更と、上の再描画の両方が重なったときに限られ、昼間の通常の操作では起きない。ただし起きると、人が流星と判断した検出が取り消しできない形で消える。
- 修正案: モード中は `renderSelectedDetections` の最後で、`selectedDetectionIds` を描画したチェックボックスのキーに絞る（または `deleteSelected` で、DOM に在ってチェックの付いたキーだけを消す）。
- 既存の「日付を切り替えても選択が残る」問題は別ブランチで直している。その修正が「再描画で一覧から消えたキー」も外すなら、この指摘も同時に解消する。どちらで直すかを決めて、もう一方に伝えること。

### [重大度: 中] 中-2 dashboard_inspection.py:36-75 検査1件のメモリは既定設定で約1.4GB に達しうる（設計の見積もりは0.8GB）

`read_frames` にフレーム数の上限が無い。また、`compute_over` の実行中も `frames` リストが生きている（`inspect_clip` が参照を持ったまま）。コンテナで測ったピーク RSS は次のとおり。

| クリップ | ユニークフレーム | ピーク RSS |
|---|---|---|
| 実クリップ 2560 幅（手元 107 本で最長） | 104 | 639 MB |
| 実クリップ 1920 幅 | 167 | 575 MB |
| 合成 2560x1440・20fps・12 秒 | 240 | **1,389 MB** |

ユニークフレーム数の上限はコードから次のように決まる。
- クリップのフレームはリングバッファ（`RingBuffer`、`deque(maxlen=int(buffer_seconds * fps))`、`meteor_detector_realtime.py:351-353`）から取り出される（`get_range`、同 `:1027-1029`）。
- `buffer_seconds` は `min(buffer, max_duration + 2)`（既定 12 秒、`meteor_detector_rtsp_web.py:533-534`）。`fps` はストリームが報告する値（`sanitize_fps`、同 `:612`）。
- 静止補完で入った重複は `read_frames` で捨てるので、ユニークフレーム数は `int(12 × 報告 fps)` を超えない。
- 20fps なら 240 フレームで、実測は約1.4GB。30fps（4月の旧クリップは 30fps）なら 360 フレームで、比例させると約2.1GB になる（実測ではない）。`max_duration` を延ばすとさらに増える。

ダッシュボードには `mem_limit` が無い。greeng4 の空きが足りなければ、ホストの OOM killer が RSS の大きい検出コンテナのプロセスを落とす可能性がある。

- 受け入れ前に必要なこと:
  - greeng4 で `free -m` と `docker stats --no-stream` を見る（昼間、検出コンテナ3台が動いている状態）。
  - カメラが報告する fps を確かめ、`12 × fps × 約5.8MB`（2560 幅のときの実測の傾き）に余裕を足した空きがあることを確かめてから、初回の検査を始める。
- 余裕が無い場合の案:
  - `inspect_clip` で `frames` を `compute_over` に渡した直後に手放す（`np.stack` の後にリストを消す。値は変わらない）。
  - ユニークフレーム数に上限を設けて `skipped` にする。
- 設計 8.2 と OPERATIONS_GUIDE には、上限の根拠（12 秒 × fps）と実測値を書き直すことを勧める。

### [重大度: 中] 中-3 判定値が実行環境のデコードで変わる。本番 amd64 では未確認

手元の `meteo-dashboard` イメージは **arm64**（`docker image inspect` の Architecture）。実装仕様書の「ダッシュボードイメージ（Linux、本番と同じ構成）」での 59/73 一致は arm64 の結果で、本番 greeng4（Intel N100、amd64）のデコード経路は確かめられていなかった。

amd64（Docker Desktop のエミュレーション、opencv-python-headless 5.1.0 / numpy 2.4.6、`requirements-docker.txt` から導入）で同じ73件を計算した結果:

- 参照（macOS）との一致は 58/73。arm64 コンテナとの一致は 61/73。3環境とも互いに少しずつ違う。
- **流星1件の値も変わった**: camera1 `meteor_20261203_043158_ea624926` が 0.617 → 0.607。
- 参照からの差は最大 0.098。分布は流星の最小 0.607、非流星の最大 0.426。
- 閾値 0.5 での判定は73件すべて正しかった。

差の幅（約 0.1）が、閾値までの余裕（流星側 0.107、非流星側 0.074）と同じ程度ある。エミュレーションでは CPU の SIMD 経路も実機と違いうるので、実機の値はさらに変わる可能性がある。自動削除はしないので、誤判定がすぐ削除につながるわけではない。ただし運用は「流星だけ外して残りを全選択で削除」なので、流星に印が付いても気づかず消す可能性はある。

- 受け入れ条件（設計 8.4 に追加する）: greeng4 のダッシュボードコンテナで同じ73件を計算し、判定がすべて正しいことと、0.45〜0.55 の検出が何件あるかを記録する。`cv2.__version__` と `platform.machine()` も残す。
- `requirements-docker.txt` の `opencv-python-headless>=4.5.0` は版を固定していない。イメージを作り直すと値が変わりうることを OPERATIONS_GUIDE に1行書くことを勧める。版を固定するかはユーザーが判断する。

### [重大度: 低] 低-1 dashboard_templates.py:3448-3488（updateDetectionLabel） モード内でラベル更新に失敗すると「流星」が選ばれた表示になる

`previous = groupEl.dataset.label || 'detected'` なので、モード内の未ラベル（`data-label=""`）で更新に失敗すると、「流星」にチェックが付いた状態に戻る（Playwright で確認: `data-label="detected"`、checked は `detected`）。DB は未ラベルのままなので、人は記録できたと誤解しうる。削除が起きる方向ではない。`previous` を `groupEl.dataset.label ?? ''` にして、空なら両方を未選択に戻すのが簡単。

### [重大度: 低] 低-2 dashboard_inspection.py:20-23, 180-207 時間帯判定と保存の失敗が見えない

- `astro_utils` の import に失敗すると `is_detection_active=None` になり、夜間でも制限なしで動く（fail-open）。現状のイメージには astral も `astro_utils.py` もあるので起きないが、起きたときにログが出ない。import 失敗時に `logger.warning` を1行出すことを勧める。
- `in_detection_window()`（`LATITUDE` が不正な場合など）と `save_inspection()`（`database is locked` が5秒続いた場合など）は1件ごとの `try` の外にある。例外が出るとワーカーが終わり、traceback は stderr にだけ出て `logger` には残らない。画面には「未検査 N 件」とだけ出て、止まった理由が分からない（`LATITUDE=abc` で実測）。`_worker` の外側に `except Exception: logger.exception(...)` を足すことを勧める。

### [重大度: 低] 低-3 documents/CONFIGURATION_GUIDE.md:142 ダッシュボードの `ENABLE_TIME_WINDOW` の説明が古い

ダッシュボード側の表は「`ENABLE_TIME_WINDOW` 既定 `false`、天文薄暮時間帯制限」のまま。今回から、この変数がダッシュボードの検査も止めるようになり、未設定時の扱いは検査では `true`（`dashboard_routes.handle_detection_window` では `false`）と分かれた。実装仕様書の「設計から外れた点 2」には書かれているが、CONFIGURATION_GUIDE には反映されていない。

### [重大度: 低] 低-4 documents/OPERATIONS_GUIDE.md（検出クリップの検査） 数値が macOS での値と推定のまま

- 「非流星の最大 0.424」は macOS での値。arm64 コンテナでは 0.393、amd64 では 0.426、流星の最小も 0.607 になりうる。環境で ±0.1 程度変わることを併記するとよい。
- 「1件あたり 10〜20 秒」: M2 上の arm64 コンテナで、104 フレームの処理は 5.7 秒、240 フレームは 12.7 秒だった。休止を含めると M2 でも 11〜25 秒になる。N100 ではこれより長くなる見込み。受け入れ確認で実測して書き直すこと。

### [重大度: 低] 低-5 documents/DETECTION_STORE.md（再検査の手順） WAL 運用中の `cp` によるバックアップ

`cp detections/detections.db ...` は、ダッシュボード稼働中（WAL モード）だと `-wal` にある直近の書き込みを含まない。Python の `sqlite3.Connection.backup()` を使うか、`-wal` / `-shm` も一緒に複製する手順にすることを勧める。

### [重大度: 低] 低-6 テストの不足

次は自動テストで守られていない。
- `detectionsKey` に `auto_suspect` / `labeled` を足したこと（外すと完了後にバッジが出ない）
- 閾値の境界（`coverage == 0.5` は印なし）
- 低-2 の、1件ごとの `try` の外で例外が出たときに `running` が false に戻ること

テンプレートのテストは文字列があるかどうかの確認だけ。選択の挙動は、今回 Playwright で手動確認した。中-1 を直す場合は、再描画後の選択が表示中のキーに絞られることを確かめる手段を残すことを勧める（テンプレートの HTML を Playwright で開き、`/detections` を差し替えて再取得する方法で再現できる）。

## セキュリティ検査結果

- パストラバーサル: DB の `clip_path` は `resolve()` 後に `DETECTIONS_DIR` 配下か確認しており、問題なし。新エンドポイントはパスを受け取らない。
- XSS: 追加した表示は固定文言と数値だけ。問題なし。
- コマンドインジェクション: シェル呼び出しなし。`cv2.VideoCapture` には解決済みのファイルパスだけを渡す。bandit（CI と同じオプション）でも指摘なし。
- 認証情報の漏洩: なし。500 応答の `str(e)` は既存ハンドラと同じパターン（内部パスが出うる）。
- CSRF: `POST /inspection/start` にトークンは無い。既存の POST・DELETE と同じで、ローカル限定運用の前提（SECURITY.md）の範囲。夜間は開始できないので、外部から起動されても影響は昼間の CPU とメモリに限られる。
- 本番リリース前の変更なので、リスク台帳への記録は不要。

## ドキュメント整合性

- API_REFERENCE・DETECTION_STORE・ARCHITECTURE・OPERATIONS_GUIDE・SECURITY: 実装と一致（低-4・低-5 を除く）。
- CONFIGURATION_GUIDE: 未更新（低-3）。
- 設計書 8.2（メモリ 0.8GB）と 8.3（「Linux で確認」）は、中-2・中-3 の実測に合わせて直すことを勧める。

## 総評

- 判定: **承認**（重大度「高」の指摘なし）
  - 中-1 は、他の端末でのラベル変更と、モード中の再描画（検査の完了、夜間の mtime 変化）が重なったときだけ起きる。昼間の1端末の操作では起きないことを確かめた。そのため「高」にはしていない。ただし起きると流星が消えるので、リリース前の修正を推奨する。
  - 中-2・中-3 はコードの欠陥ではなく、本番での前提が確かめられていない点。greeng4 での受け入れ確認の条件とする。
- 既存の失敗3件の扱いは正しい:
  - `test_create_app_go2rtc_asset_proxy` と `test_dashboard_config_reads_stream_settings` は、HEAD でもコンテナ内で失敗する。
  - `test_generate_compose_mask_path_failure` は、未追跡の `masks/` を隠すと通る。
- release-managerへの申し送り:
  1. 中-1 は、別ブランチの選択の修正（日付切り替えで選択が残る件）と同時に直すかを決めること。直さずにリリースする場合は、OPERATIONS_GUIDE に「印付き一覧で選択したまま、別の端末でラベルを付けない」と書くこと。
  2. デプロイ後、初回の検査を押す前に、greeng4 の空きメモリ（`free -m`）とカメラの報告 fps を確かめる（中-2。20fps なら 1 件で約1.4GB）。実行中は `docker stats meteor-dashboard` の最大値を記録する。
  3. greeng4 のダッシュボードコンテナで73件を再計算し、判定がすべて正しいことを確かめる（中-3）。`cv2.__version__` と `platform.machine()` も記録する。
  4. コミット時に `scripts/analyze_track_features.py` を `git add` する。`documents/IP_CHANGE_GUIDE.md` と `documents/index.md` の staged 変更は混ぜない。
  5. API_REFERENCE の「次版（未リリース）」を確定した版番号に書き換える。

## 是正処置記録

「承認」のため必須の是正はない。中の指摘は推奨と受け入れ条件として記録する。

| 指摘番号 | 指摘内容の要約 | 是正期限 | 是正担当 | 是正状況 |
|---------|-------------|---------|---------|---------|
| 中-1 | 再描画で一覧から消えた検出が選択に残り削除される | リリース前（推奨） | developer | 未対応 |
| 中-2 | 1件で約1.4GB（20fps）。greeng4 の空きメモリを確認 | 初回検査前 | ユーザー / release-manager | 未対応 |
| 中-3 | amd64 実機での判定値が未確認 | 受け入れ確認時 | ユーザー / developer | 未対応 |
