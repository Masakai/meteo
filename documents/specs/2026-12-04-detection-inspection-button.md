# 実装仕様書: 検出一覧の「検査」ボタン（未ラベル検出のオフライン自動判定と、印付き検出の確認・削除）

- 作成日: 2026-12-04
- 対象プロジェクト: meteo
- 要件トレーサビリティ: ユーザー要件（2026-12-04）「検査ボタンで未ラベルの検出クリップをまとめて検査し、流星らしくないものに『自動判定：流星でないかも』の印を付ける。一覧で確かめて一括削除する。リアルタイム判定・自動削除はしない」。オープンクエスチョン Q1〜Q10 のユーザー回答（2026-12-04）
- 関連設計書: `documents/designs/2026-12-04-detection-inspection-button.md`
- 関連Issue / PR: なし（未コミット）

## 概要

ダッシュボードに「検査」ボタンを追加した。押すと、未ラベル・未削除・未検査の検出クリップをバックグラウンドのスレッドで1件ずつ判定し（`seg_clean_coverage < 0.5` で印）、結果を新テーブル `detection_inspections` に保存する。一覧には印のバッジと、印付き未ラベル検出を日付をまたいで表示するモードを追加した。削除は既存の選択削除で行う。検出の時間帯（夜間）には検査しない（Q9 の回答による）。

## 変更ファイル一覧

| ファイル | 変更種別 | 変更内容 |
|---------|---------|---------|
| `dashboard_inspection.py` | 追加 | 判定関数（`read_frames` / `compute_over` / `segment_clean_coverage` / `inspect_clip`）、時間帯判定 `in_detection_window`、検査ワーカー（`start` / `_worker` / `get_status`） |
| `detection_store.py` | 修正 | `_SCHEMA_SQL` に `detection_inspections` を追加。`list_uninspected` / `count_uninspected` / `save_inspection` / `get_inspection_flags` を追加 |
| `dashboard_routes.py` | 修正 | `handle_inspection_start` / `handle_inspection_status` を追加。`_build_detections_payload` に `auto_suspect` / `labeled` を追加 |
| `dashboard.py` | 修正 | `POST /inspection/start`・`GET /inspection/status` のルート登録 |
| `dashboard_templates.py` | 修正 | 検査ツールバー、進捗ポーリング、バッジ、印付き一覧モード、モード内のラジオ未選択表示、関連 CSS、`detectionsKey` に `auto_suspect` / `labeled` を追加 |
| `tests/test_dashboard_inspection.py` | 追加 | 判定関数・`inspect_clip`・`read_frames`・時間帯判定・ワーカーのテスト（26件） |
| `tests/test_detection_store.py` | 修正 | 新テーブル・新関数のテスト（6件） |
| `tests/test_dashboard_routes.py` | 修正 | 新ハンドラと payload 追加項目のテスト（7件） |
| `tests/test_dashboard_app.py` | 修正 | ルート登録のテスト（1件） |
| `tests/test_dashboard_templates.py` | 修正 | ツールバー・モード・選択解除の断片のテスト（1件） |
| `documents/API_REFERENCE.md` | 修正 | バージョン履歴（「次版（未リリース）」として記載）、エンドポイント一覧、`/inspection/start`・`/inspection/status` の節、`/detections` の新項目 |
| `documents/DETECTION_STORE.md` | 修正 | `detection_inspections` のスキーマと列、4関数、エラー再検査の手順 |
| `documents/ARCHITECTURE.md` | 修正 | コンポーネント図に `dashboard_inspection.py`、API 一覧、設計のポイント「9. 検出クリップの検査」（スレッド構成とシーケンス図）、関連ファイル |
| `documents/OPERATIONS_GUIDE.md` | 修正 | 「検出クリップの検査」節（使い方、夜間停止、初回の所要時間、検証用 SQL） |
| `documents/SECURITY.md` | 修正 | パストラバーサル対策に検査ワーカーの境界確認を追記 |

`Dockerfile.dashboard`・`requirements*.txt`・変更禁止ファイル（`meteor_detector_common.py` / `meteor_detector_realtime.py` / `astro_utils.py`）は変更していない。`astro_utils.is_detection_active` は import して呼ぶだけ。`Dockerfile.dashboard` は既に `COPY astro_utils.py .` している。

## 実装の詳細

### dashboard_inspection.py

- 判定関数は `scripts/analyze_track_features.py` から移植した。式・順序・型（`int16`、`round(..., 3)`）は変えていない。
  - `read_frames`: 違いは `cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])` で開くことと、戻り値を `(frames, fps)` に絞ったことだけ。
  - `compute_over`: スクリプト `blobs_per_frame` の先頭から `over &= ~persistent` まで。メモリを減らすため `stack` / `bg` / `diff` を使い終わった時点で `del` する。OSD 除外の幅判定に使う `stack.shape[2]` は `del` の前に `width` に取っておく（値は同じ）。
  - `segment_clean_coverage`: そのまま。
  - `inspect_clip`: 設計 6.1 のとおり `no_points` / `too_few_frames` / `short_segment` / `ok`。
- `in_detection_window()`: `ENABLE_TIME_WINDOW`（既定 `"true"`）が `"true"` で、`astro_utils` が import できたときだけ、`LATITUDE` / `LONGITUDE` / `TIMEZONE`（既定は既存コードと同じ `35.3606` / `138.7274` / `Asia/Tokyo`）で `is_detection_active()` を呼ぶ。環境変数は呼び出しのたびに読む。
- ワーカー: `_lock` と `_thread` で二重起動を防ぐ。`os.nice(19)` を最初に呼ぶ。対象を新しい順に処理し、各件の前に `in_detection_window()` を確かめ、時間帯なら `stopped_by_window=True` にして止める（処理中のクリップは最後まで処理する）。`clip_path` が空なら `clip_missing`。それ以外は `(DETECTIONS_DIR.resolve() / clip_path).resolve()` が配下でなければ `bad_path`、ファイルが無ければ `clip_missing`。例外は `error`（`"型: メッセージ"` の先頭200文字）として保存して次へ進む。1件ごとに処理時間と同じだけ `time.sleep` する。
- `get_status()`: `_state` のコピーに `pending`（`count_uninspected`）と `in_detection_window` を足す。

### detection_store.py

- 設計 6.2 のとおり。`list_uninspected` と `count_uninspected` は WHERE 句を定数 `_UNINSPECTED_WHERE` で共有する（条件のずれを防ぐため）。`save_inspection` は `INSERT OR IGNORE`、`inspected_at` は `datetime.now().isoformat(timespec="seconds")`。

### dashboard_routes.py / dashboard.py

- `handle_inspection_start`: 検出の時間帯なら 409 `{"success": false, "started": false, "error": "detection time window", "total": 0}`。それ以外は設計 6.3 のとおり 200 / 409 / 500。リクエストボディは読まない。
- `handle_inspection_status`: `Cache-Control: no-store` 付きで `get_status` を返す。
- `_build_detections_payload`: `get_inspection_flags` を1回呼び、`auto_suspect`（集合に含まれるか）と `labeled`（生の `label` が空でないか）を足す。手動録画は両方 `false`。

### dashboard_templates.py

- 「最近の検出」見出しの下に、検査ボタン・状態表示・「流星でないかも（未ラベル） N 件」ボタン（1件以上のときだけ表示）を置いた。
- 状態表示: 実行中は「done / total 件（印・判定不能・エラー）」、検出の時間帯は「検出時間帯のため停止中（未検査 N 件）」でボタンを無効化、それ以外は「未検査 N 件」。ページ表示時に1回取得し、実行中は3秒ごと、検出の時間帯は60秒ごとに取り直す（朝に時間帯が明けたらボタンが自動で有効に戻るように）。実行中→終了に変わったら `updateDetections()` を呼ぶ。タブが非表示でダッシュボードが一時停止中（`dashboardBackgroundPaused`）のときは `updateDetections()` が何もしないので、終了の取り直しを持ち越し、3秒ごとの確認を続けて、復帰後に取り直す（昼間は `pollDetections()` が `/detections_mtime` を見ないため、ここで取り直さないとバッジが出ない）。
- 印付き一覧モード（`suspectMode`）: 対象を `auto_suspect && !labeled` に差し替える。見出しに件数と「通常表示に戻る」。「それ以外を一括削除」は出さない。モードに入る・出るときに `selectedDetectionIds.clear()`。カレンダーの日付を押すとモードを抜ける。
- モード内のラジオ: 未ラベルはどちらも未選択（`data-label=""`）。ラベル更新が成功したら、ローカルの記録を `labeled=true` に更新し、モード中ならそのキーを `selectedDetectionIds` から外して再描画する（DOM から外して、その後の「全選択」で拾われないようにする）。
- `updateDetections()` の差分判定キー `detectionsKey` に `auto_suspect` と `labeled` を足した。足さないと、検査完了後の再取得でも差分なしと判定されてバッジが出ない。

## 移植の同一性確認（設計 8.3）

ラベル付き73件（流星13件・非流星60件）のクリップに `dashboard_inspection.inspect_clip` を当て、`pf.csv` の `clean0` と `tmp/track_features/features_20261201_04_v2.csv` の `seg_clean_coverage` をカメラ名＋ファイル名で突き合わせた（73件すべて結合できた）。確認用スクリプトは scratchpad に置いた（リポジトリには入れていない）。

| 環境 | OpenCV / numpy | 一致（小数第3位まで） | suspect の正誤 |
|---|---|---|---|
| ホストの `.venv`（macOS） | opencv-python 5.0.0.93 / 2.5.2 | **73件中73件が両方の CSV と一致** | 流星13件すべて 0、非流星60件すべて 1 |
| ダッシュボードイメージ（Linux、本番と同じ構成。`docker compose run` で手元の `meteo-dashboard` イメージをビルドし直した） | opencv-python-headless 5.1.0 / 2.4.6 | **73件中59件が一致。14件（すべて非流星）が不一致** | 流星13件すべて 0、非流星60件すべて 1 |

- 不一致14件の例: camera2 `meteor_20261203_174505_9ca5a1a1` が参照 0.424 → 0.322、camera1 `meteor_20261203_183739_2d8ddbd5` が 0.275 → 0.353。上がるものも下がるものもある。
- コンテナ内で14件を (1) 移植版、(2) `CAP_PROP_N_THREADS` 指定なしの `CAP_FFMPEG`、(3) スクリプトの `read_frames` + `blobs_per_frame` そのもの、の3通りで計算すると、14件すべて3通りが同じ値になった。移植やスレッド数指定による違いではない。設計 8.3 は「一致しなければ以降に進まない」としているが、スクリプト自体が同じ環境で同じ値を出すことを確かめたので、移植の同一性は満たしていると判断して先に進んだ。
- 同じクリップのデコード結果（BGR フレームの MD5）は、ホストとコンテナで異なっていた（値が一致したクリップでも異なる）。フレーム数は一致した。
- コンテナの OpenCV をホストと同じ版（opencv-python-headless 5.0.0.93）に入れ替えても、フレームの MD5 と14件の値はコンテナの値のままだった。OpenCV の版の違いではなく、macOS 用と Linux 用のビルド（同梱の FFmpeg やその設定）の違いによると推測する。どの部品が原因かは確かめていない。
- コンテナでも閾値 0.5 による判定は73件すべて変わらなかった（流星の最小 0.617、非流星の最大 0.393）。

### ワーカー経由の確認（DB から読む経路）

上の確認は JSONL から座標を取っていたので、ワーカーが DB の `clip_path` / `raw_json` から読む経路も、ダッシュボードイメージで確かめた。DB とクリップを scratchpad に複製し（シンボリックリンクではなく実体のコピー）、未ラベルの行をすべて削除済みにしたうえで、73件のうち10件（流星3件・非流星7件、うち4件はコンテナで値が変わる14件から）を未ラベルにし、クリップの無い未ラベル行を1件残した。`DETECTIONS_DIR` を複製先、`ENABLE_TIME_WINDOW=false` にして、Flask のテストクライアントで `POST /inspection/start` → `/inspection/status` を終了までポーリング → `GET /detections` を実行した。

- 開始 200（total 11）、2回目の開始は 409。
- 終了時の状態: done 11、suspect 7、skipped 1（クリップの無い行が `clip_missing`）、error 0、`stopped_by_window` false。
- 保存された `coverage` 10件は、すべてコンテナでの73件確認の値と一致した。流星3件は suspect 0、非流星7件は suspect 1。`/detections` の `auto_suspect` も suspect と一致し、`labeled` は全件 false、`label` は従来どおり `detected` に丸められていた。検査後も未ラベル行は11件のままで、`label` 列は変わっていない。
- 11件（スリープ込み）で 65 秒（Apple M2 上の Docker Desktop）。

## テスト結果

| テストコマンド | 結果 |
|-------------|-----|
| `docker compose run --rm --no-deps -v "$PWD":/src -w /src dashboard sh -c "pip install -q pytest && pytest -q -p no:cacheprovider tests/test_dashboard_inspection.py tests/test_detection_store.py tests/test_dashboard_routes.py tests/test_dashboard_app.py tests/test_dashboard_templates.py"`（設計 9.1 のコマンドに `-p no:cacheprovider` を足した） | 139 passed, 1 failed |
| 上と同じイメージで `pytest -q -p no:cacheprovider`（全テスト） | 369 passed, 3 failed |
| ホストの `.venv` で `pytest -q --cov=. --cov-report=term`（CI と同じ形） | 371 passed, 1 failed。カバレッジ合計 74%（`dashboard_inspection.py` 97%、`detection_store.py` 94%） |
| `flake8`（`.flake8`、max-line-length 120）を変更・追加した Python ファイルと `scripts/analyze_track_features.py` に実行 | 指摘なし |

失敗はすべて今回の変更と無関係。

- `tests/test_dashboard_app.py::test_create_app_go2rtc_asset_proxy`・`tests/test_dashboard_config.py::test_dashboard_config_reads_stream_settings`: コンテナ内だけで失敗する（`/.dockerenv` の有無やコンテナの環境変数に依存）。HEAD（0371200）の worktree を同じコンテナで実行しても同じ2件が失敗した。
- `tests/test_generate_compose.py::test_generate_compose_mask_path_failure`: 作業ツリーにある未追跡の `masks/camera1_mask.png`（手動更新済みマスク）があるとスキップの経路に入り失敗する。`generate_compose.py` とそのテストは変更していない。
- `flake8 .` の指摘は未追跡ディレクトリ（`masks/work_*`、`brag-output/`）だけで、リポジトリ管理下のファイルには無い。

ドキュメントに書いたコマンドの確認:

- `docker exec -i meteor-dashboard python3 - <<'PY' ...`（検証用 SQL）と、`DETECTION_STORE.md` の `DELETE FROM detection_inspections WHERE status = 'error'` の一行は、本文の Python 部分を scratchpad の DB の複製に対して実行して動くことを確かめた。コンテナ名 `meteor-dashboard` は `generate_compose.py` の `container_name`、DB パス `/output/detections.db` は `dashboard_config.py` の `DETECTIONS_DIR` 既定値（`/app/detections` が無いとき `/output`）による。
- ダッシュボードイメージに `sqlite3` コマンドが無いことは `which sqlite3` で確かめた。

## 設計から外れた点・設計に無かった判断

1. **夜間停止（Q9）**: 設計は「制限を入れない」だったが、ユーザー回答により入れた。`/inspection/status` に `in_detection_window` と `stopped_by_window` を、`/inspection/start` に 409 `"detection time window"` を追加した。
2. **`ENABLE_TIME_WINDOW` が `true` 以外のとき**: ユーザー回答に定めが無い。検出器（`meteor_detector_rtsp_web.py:635`）はこのとき終日検出するため、「検出の時間帯は止める」をそのまま当てると検査が一度も動かない。そこで制限をかけない（いつでも検査できる）ことにした。未設定時の既定は検出器と同じ `true`（`dashboard_routes.handle_detection_window` の既定は `false` で、こちらとは異なる）。本番の compose は `ENABLE_TIME_WINDOW=true` を渡している。
3. **時間帯中のポーリング**: 検出の時間帯に60秒ごとに状態を取り直す（設計は実行中の3秒ごとだけ）。朝になってもボタンが無効のまま残るのを避けるため。
4. **ラベル更新後のローカル記録の更新と再描画**: 設計は「次回の再描画でモードの一覧から外れる」としていた。既存の `updateDetectionLabel` は一覧を再取得しないため、ローカルの記録を更新してすぐ再描画するようにした。通常表示でも記録の `labeled` を更新する（件数ボタンを正しくするため。再描画はしない）。
5. **`detectionsKey` への2項目追加**: 設計に記載が無いが、足さないと完了後の再取得でバッジが出ないため追加した。
6. **API_REFERENCE のバージョン番号**: 新版の番号は release-manager が決めるため、履歴の見出しを「次版（未リリース）」とした。`VERSION` と `CHANGELOG.md` は変更していない。
7. **`list_uninspected` / `count_uninspected` の WHERE 句を定数で共有**: 2関数の条件がずれないようにするため。
8. **`clip_path` が空の検出は `clip_missing`**: 設計の手順のままだと `DETECTIONS_DIR` 自身に解決されて `bad_path` になる。`bad_path` は「配下の外を指すパス」の意味で使うため、空は `clip_missing` とした。
9. **非表示タブでの完了時の取り直しの持ち越し**: 上記「dashboard_templates.py」のとおり。設計に記載なし。
10. **テストコマンドに `-p no:cacheprovider` を追加**: ソースを書き込み可能でマウントするので、`.pytest_cache` をリポジトリに作らないため。

## 残課題・既知の制限

- **デコード環境による値の違い**: 上記のとおり、ダッシュボードイメージ（Linux）では非流星14件で値が参照（macOS で計算）と小数第2位から変わる。今回の73件では判定は変わらなかったが、閾値付近（0.45〜0.55）の検出では判定が環境で入れ替わりうる。閾値 0.5 は macOS の値で決めたもので、Linux の値での分離（流星の最小 0.617、非流星の最大 0.393）も保たれている。`requirements-docker.txt` は変更していない（版を固定するかはユーザー判断）。受け入れ確認（設計 8.4 の 3）で `cv2.__version__` を記録すること。
- 9.6 の手動確認のうちスマートフォン幅の表示と、8.4 の greeng4 での受け入れ確認は未実施。選択の扱い (1)〜(3) は、第1回レビューと今回のレビュー対応で Playwright（Chromium headless）で確かめた（下記「レビュー対応」）。
- 既存の挙動として、一覧の再描画（5秒ごとのポーリングで差分があったとき等）は「選択した N 件を削除」ボタンを「0 件」・無効の表示に戻すが、`selectedDetectionIds` とチェックボックスは残る。通常表示では直していない（スコープ外）。印付き一覧モードでは、第1回レビュー中-1 の修正で描画のたびに選択を表示中の検出に絞り、ボタンの件数も描き直す（下記「レビュー対応」）。
- 10.1 の既存の食い違い（ドキュメントのラベル値、bulk_delete のレスポンス例、一括削除ボタンの件数、通常表示で日付を切り替えても選択が残る挙動）は Q10 の回答どおり直していない。
- `scripts/analyze_track_features.py` は Q6 の回答でコミット対象に含めるが、未追跡のまま。中身は変えていない。コミット時に `git add` すること。
- リポジトリには今回と無関係の staged 変更（`documents/IP_CHANGE_GUIDE.md`、`documents/index.md`）がある。コミット時に混ぜないこと。

## reviewerへの引き継ぎ事項

- `dashboard_inspection.compute_over` の `del` の入れ方で値が変わっていないか（ホストで73件一致を確認済み）。
- `handle_inspection_start` の時間帯チェックと `start()` の間の競合: 時間帯チェックは `_lock` の外。境目の瞬間に開始しても、ワーカーが最初の1件の前に再チェックして止まる。
- 印付き一覧モードの選択解除の3か所（入る・出る・ラベル更新成功）と、ラベル更新後に DOM から外す処理（`dashboard_templates.py` の `updateDetectionLabel` / `enterSuspectMode` / `exitSuspectMode`）。
- `in_detection_window()` は `/inspection/status` のたび（実行中は3秒ごと）に astral の計算をする。重さは測っていない。

## レビュー対応（第1回: documents/reviews/2026-12-04-detection-inspection-button.md）

対応日: 2026-12-04。中-2（メモリ）と中-3（本番 amd64 での73件再計算）は、デプロイ後の受け入れ確認で扱うためコードは変えていない。

### 変更ファイル

| ファイル | 変更内容 |
|---|---|
| `dashboard_templates.py` | 中-1・低-1・低-2（状態表示） |
| `dashboard_inspection.py` | 低-2（import 失敗のログ、ワーカー外側の例外、`failed`） |
| `tests/test_dashboard_inspection.py` | 低-6（閾値の境界、外側例外）、低-2（import 失敗時の warning） |
| `tests/test_dashboard_templates.py` | 低-6（`detectionsKey`）、中-1・低-2 の文字列確認 |
| `tests/test_dashboard_routes.py` | `/inspection/status` のキーに `failed` を追加 |
| `documents/CONFIGURATION_GUIDE.md` | 低-3 |
| `documents/OPERATIONS_GUIDE.md` | 低-4、中-1（削除対象の説明）、低-2（止まったときの表示） |
| `documents/DETECTION_STORE.md` | 低-5 |
| `documents/API_REFERENCE.md` | 低-2（`failed` フィールド） |

### 中-1 再描画で一覧から消えた検出が選択に残る

印付き一覧モードのときだけ、次の2か所で選択を絞る。通常表示の選択は変えていない（日付切り替えで選択が残る件は別ブランチの担当）。

- `renderSelectedDetections`: 表示する検出（`dateItems`）を決めた直後、0件の早期 return より前に、`selectedDetectionIds` を表示する検出のキーに絞る。描画の最後に `updateSelectDeleteButton()` を呼び、ボタンの件数をチェックの数に合わせる。
- `deleteSelected`: 削除の前に、DOM にあってチェックの付いたチェックボックスのキーだけに絞る。確認ダイアログの件数も絞った後の数になる。

### 低-1 ラベル更新失敗時の戻し

`previous` を `groupEl.dataset.label ?? ''` にした。空（印付き一覧の未ラベル）なら `data-label=""` にして両方のラジオを未選択に戻す。個別削除ボタンは `previous === 'post_detected'` のときだけ表示する（従来の値 `detected` / `post_detected` では従来と同じ結果）。

### 低-2 時間帯判定と保存の失敗

- `astro_utils` を import できなかったときは、`start()` のたびに `logger.warning` を1行出す。import 時に出すと、`dashboard.py` の `logging.basicConfig`（`dashboard_routes` の import より後）より前なので `LOG_FILE` に入らないため、開始時にした。コンテナで `sys.modules["astro_utils"] = None` にして `dashboard.create_app()` から `POST /inspection/start` を呼び、`LOG_FILE` に warning が入ることを確かめた。時間帯の制限をかけない挙動（fail-open）は変えていない。
- `_worker` の `for` を囲む `try` に `except Exception` を足し、`logger.exception("inspection aborted")` を出して `_state["failed"]` に `"型: メッセージ"`（先頭200文字）を入れる。`start()` で `None` に戻す。`finally` は従来どおり `running=False` にする。
- 画面: 実行中でも時間帯でもないとき、`failed` があれば「検査が途中で止まりました（理由）。未検査 N 件」と出す（`textContent` で入れる）。
- 確認した制限: `LATITUDE=abc` のような設定の誤りでは、ワーカーは始まらない。Flask テストクライアントで確かめたところ、`POST /inspection/start` はハンドラ冒頭の `in_detection_window()` で 500（`{"success": false, "error": "could not convert string to float: 'abc'"}`）、`GET /inspection/status` も `get_status()` 内の同じ呼び出しで 500 になる。`failed` が画面に届くのは、保存の失敗など `/inspection/status` 自体は答えられる場合。設定の誤りで `/inspection/status` が 500 になる点は今回直していない。

### 低-3〜低-5 ドキュメント

- 低-3: CONFIGURATION_GUIDE のダッシュボード側 `ENABLE_TIME_WINDOW` を「既定 `false`（検査は `true`）」にし、検査を止めること、未設定時の扱いが `/detection_window` と検査で違うこと、`generate_compose.py` がカメラと同じ値（既定 `true`）を渡すことを書いた。
- 低-4: OPERATIONS_GUIDE の「非流星の最大 0.424」に macOS の値であること、arm64 / amd64 コンテナでの値、差が最大 0.1 程度、本番は未確認、を併記した。所要時間は M2 上の arm64 コンテナでの実測（処理 5.7〜12.7 秒、休止込み 11〜25 秒）に置き換え、N100 は未計測と書いた。N100 の数値は書いていない。
- 低-5: DETECTION_STORE のトラブルシューティングにある `cp detections/detections.db ...` の2か所（既存の「DB 削除前」と今回追加の「再検査」）を、`docker exec meteor-dashboard python3 -c "... src.backup(dst) ..."`（`sqlite3.Connection.backup()`）に置き換えた。コンテナにもホストにも `sqlite3` CLI がある保証はないため Python にした。ダッシュボード停止時は `-wal` / `-shm` も複製する旨を書いた。復元手順（`cp detections.db.bak_<timestamp> detections.db`）は対象外とした。

### 確認

| 確認 | 方法 | 結果 |
|---|---|---|
| 全テスト | `docker compose run -T --rm --no-deps -v "$PWD":/src -w /src dashboard sh -c "pip install -q pytest; pytest -q -p no:cacheprovider"` | 374 passed, 3 failed（既知の3件: `test_create_app_go2rtc_asset_proxy`、`test_dashboard_config_reads_stream_settings`、`test_generate_compose_mask_path_failure`）。修正前の 369 passed から、追加した5件（閾値の境界2件、外側例外2件、import 失敗時の warning 1件）が増えた |
| flake8 | ホストの `.venv` で、追跡済みの全 Python ファイルと未追跡の `dashboard_inspection.py`・`tests/test_dashboard_inspection.py`・`scripts/analyze_track_features.py` | 指摘なし。CI と同じ `flake8 .` では 37 件出るが、すべて未追跡の `brag-output/`（31件）と `masks/`（6件）。CI のチェックアウトには含まれない |
| 中-1 の再現と解消 | 修正前（scratchpad に退避した `dashboard_templates.py`）と修正後の `render_dashboard_html` の出力を Playwright（playwright-core、Chromium headless shell）で開き、`page.route` で `/detections` などを差し替えた。印付き一覧で全選択（a1・a2・a3）→ a2 を `labeled=true` に → `updateDetections()` → a1 のチェックを外す → 削除 | 修正前: 再取得後も選択は a1・a2・a3、ボタンは「0 件」。a1 を外すと「2 件」、削除で `DELETE /detection/camera1/a2` と `/a3` が送られた（レビューの再現と同じ）。修正後: 再取得後の選択は a1・a3、ボタンは「2 件」。a1 を外すと「1 件」、削除で送られたのは `/a3` だけ |
| `deleteSelected` 単体の絞り込み | 修正後の HTML で a3 だけチェックし、JS から画面に無いキー `camera1::zzz` を選択に足して削除 | 送られたのは `/a3` だけ |
| 合格項目 (1)〜(3) の退行 | 同じ方法 | (1) モードに入ると選択は空・「0 件」無効。(2) 全選択後に a2 を「流星」にすると選択 a1・a3、削除は a1・a3。(3) 戻ると選択は空、DELETE は送られない。修正前と同じ結果 |
| 通常表示の削除 | 日付 2026-12-03 で全選択して削除 | a1・a2 の DELETE が送られた（変化なし） |
| 通常表示のラベル更新失敗 | 「それ以外」の検出で「流星」を押し、ラベル API を失敗させる | 修正前・修正後とも `data-label="post_detected"`、「それ以外」にチェック、削除ボタンは表示（変化なし） |
| 低-1 | ラベル API を失敗させ、印付き一覧の未ラベルで「流星」を押す | 修正前: `data-label="detected"`、「流星」にチェック。修正後: `data-label=""`、どちらも未選択、削除ボタンは非表示 |
| 低-2 表示 | `/inspection/status` に `failed: "OperationalError: database is locked"` を返す | 修正前: 「未検査 5 件」。修正後: 「検査が途中で止まりました（OperationalError: database is locked）。未検査 5 件」 |
| 低-5 のコマンド | ダッシュボードイメージで、手元の `detections/detections.db` の複製を WAL にし、自動チェックポイントを止めて 1,000 行を書いた接続を開いたまま、ドキュメントのコマンド（`docker exec meteor-dashboard` の後ろの部分）を実行 | バックアップは `integrity_check` ok、WAL にだけある 1,000 行を含む。比較として `cp` した `detections.db` には書いたテーブルが無かった |

Playwright のスクリプトと検証用の HTML はセッションの一時領域に置き、リポジトリには入れていない。

### reviewerへの引き継ぎ事項（第2回）

- 中-1 は印付き一覧モードに限って直した。別ブランチ（日付切り替えで選択が残る件）の修正と重なるのは `renderSelectedDetections` と `deleteSelected` の冒頭。マージ時に、`suspectMode` の絞り込みが残っているか確かめること。
- `deleteSelected` の DOM による絞り込みは印付き一覧モードのときだけ。通常表示の手動録画（`manual::`）の選択には影響しない。
- 低-2 の `failed` は、`LATITUDE` の誤りのような設定の誤りでは画面に届かない（上記）。
