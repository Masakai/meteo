# 実装仕様書: 検査の判定しきい値を設定画面から変更できるようにする

- 作成日: 2026-12-05
- 対象プロジェクト: meteo
- 要件トレーサビリティ: ユーザー要件（2026-12-05）「閾値を設定から修正できるようにしておいて」。方針1〜5（呼び出し元の指示）
- 関連設計書: なし（`documents/designs/2026-12-04-detection-inspection-button.md` の続き）
- 関連Issue / PR: なし（未コミット）

## 概要

検査ボタンの判定しきい値（従来は `SUSPECT_BELOW = 0.5` 固定）を、設定画面から 0〜1 の範囲で変えて保存できるようにした。一覧の印（`auto_suspect`）は、保存済みの `coverage` と今のしきい値から表示時に決める。しきい値を変えると検査済みの検出にもすぐ反映され、再検査は要らない。

## 変更ファイル一覧

| ファイル | 変更種別 | 変更内容 |
|---------|---------|---------|
| `dashboard_inspection.py` | 修正 | `SUSPECT_BELOW` を `DEFAULT_SUSPECT_BELOW` に改名。`SETTINGS_FILE`、`validate_suspect_below` / `load_suspect_below` / `save_suspect_below` を追加。`inspect_clip` は `suspect` を返さず、`_worker` が開始時のしきい値で `suspect` 列の値を決める |
| `detection_store.py` | 修正 | `get_inspection_flags(db_path, suspect_below)` を `coverage < ?` に変更。`count_inspection_flags` を追加 |
| `dashboard_routes.py` | 修正 | `_build_detections_payload` がしきい値を読んで印を決める。`handle_detections_mtime` が設定ファイルの更新時刻も見る。`handle_inspection_settings_get` / `_post` を追加 |
| `dashboard.py` | 修正 | `GET` / `POST /inspection/settings` のルート登録 |
| `dashboard_templates_settings.py` | 修正 | 「自動判定（流星でないかも）」欄（入力・保存ボタン・現在値・既定値・件数）と JS を追加 |
| `tests/test_dashboard_inspection.py` | 修正 | 検証・読み書きのテスト、ワーカーが今のしきい値で `suspect` を保存するテストを追加。`inspect_clip` のしきい値テストを置き換え |
| `tests/test_detection_store.py` | 修正 | `get_inspection_flags` を coverage としきい値で判定するテストに変更。`count_inspection_flags` のテストを追加 |
| `tests/test_dashboard_routes.py` | 修正 | しきい値で `auto_suspect` が変わること、GET/POST、400 の13パターン、`/detections_mtime` のテストを追加 |
| `tests/test_dashboard_app.py` | 修正 | ハンドラを差し替えずに POST → `/detections` のバッジが変わる結合テストを追加 |
| `tests/test_dashboard_templates_settings.py` | 修正 | 設定欄の存在と、カメラ設定の `fields` に含まれないことのテストを追加 |
| `documents/API_REFERENCE.md` | 修正 | 「次版（未リリース）」節を新設、エンドポイント一覧、`/inspection/settings` の節、`auto_suspect`・`/detections_mtime` の説明 |
| `documents/OPERATIONS_GUIDE.md` | 修正 | 「判定しきい値の変更」を追加。精度検証の集計 SQL を `suspect` 列ではなく `coverage < THRESHOLD` に変更 |
| `documents/CONFIGURATION_GUIDE.md` | 修正 | 「検査の判定しきい値（再ビルド不要）（次版）」を追加 |
| `documents/DETECTION_STORE.md` | 修正 | `suspect` 列の位置づけ、`get_inspection_flags` の新シグネチャ、`count_inspection_flags` |
| `documents/ARCHITECTURE.md` | 修正 | 検査の節に印の決め方と保存先、API 一覧に `/inspection/settings` |
| `documents/SECURITY.md` | 修正 | パストラバーサル対策の節に `/inspection/settings` の入力検証を追記 |

## 実装の詳細

### dashboard_inspection.py

- 保存先は `DETECTIONS_DIR/runtime_settings/inspection.json`（`{"suspect_below": 0.5}`）。`runtime_settings/` はカメラコンテナが `camera{i}.json` を置く既存のディレクトリ（`detection_state.py` 116行）で、ダッシュボードの検出ディレクトリ走査（`dashboard_routes.py` の `iterdir()`）は今もこのディレクトリを通っている。`detections.jsonl` も `manual_recordings` も無いので何も起きない。カメラの内部名は `camera{i}` 固定なので `inspection.json` とは衝突しない。
- `validate_suspect_below`: `bool` は `int` の派生なので明示的に拒否する。文字列は数値として扱わない。`math.isfinite` で NaN・無限大を拒否し、0〜1 の範囲外を拒否する。読み込みと POST の両方でこの関数を使う。
- `load_suspect_below`: ファイルが無ければ既定値。壊れている・キーが無い・範囲外なら警告ログを出して既定値。
- `save_suspect_below`: `runtime_settings/` を作り（既存ならそのまま）、同じディレクトリに `mkstemp` で一時ファイルを作って書き、`os.replace` で置き換える。`mkstemp` は 0600 で作るので、`detections.db` と同じ 0644 にしてから置き換える。失敗時は一時ファイルを消す。
- `inspect_clip` は `suspect` を返さないようにした。`_worker` が `start()` 時に読んだしきい値で `suspect` を決め、`suspect` 列と進捗の `suspect` 件数に使う。既存テストのフェイク `inspect_clip(path, start, end)` の3引数のシグネチャは変えていない。

### detection_store.py

- `get_inspection_flags(db_path, suspect_below)`: `WHERE coverage < ?`。NULL は比較が NULL になるので外れる。`suspect` 列は見ない。
- `count_inspection_flags(db_path, suspect_below)`: `detection_inspections` を `detections` に LEFT JOIN し、`all` = しきい値未満の検査結果の全件、`unlabeled` = そのうち未削除かつラベルが空/NULL の件数を返す。`unlabeled` は一覧の「流星でないかも（未ラベル） N 件」と同じ条件になる。

### dashboard_routes.py

- `_build_detections_payload`: `/detections` を組み立てるたびに `load_suspect_below(DETECTIONS_DIR)` を読む。キャッシュはリクエストごとに作り直されるので（`get_detection_cache_snapshot` → `_refresh_detection_cache`）、保存直後の取得から新しいしきい値になる。
- `handle_detections_mtime`: `detections.db` と設定ファイルの更新時刻の新しい方を返す。開いたままの検出一覧が、次のポーリングで取り直す。ただしポーリング（`dashboard_templates.py` の `pollDetections`）は、バックグラウンド停止中と、時間帯制限が有効で検出の時間帯の外にいる間は `/detections_mtime` を呼ばないので、その間は開き直すまで変わらない。ブラウザで確かめたのは「保存後に一覧を開き直す」経路だけで、開いたままのタブの更新は単体テスト（`mtime` が設定ファイルの時刻になること）だけで確かめた。
- `handle_inspection_settings_post`: JSON の `suspect_below` だけを読む。不正な JSON・UTF-8 でない・dict でない・キーが無い・値が不正は、すべて `ValueError`（`JSONDecodeError` / `UnicodeDecodeError` も派生）として 400 を返す。保存後に `_refresh_detection_cache(force=True)` を呼ぶ。
- GET と POST は同じ形で `suspect_below` / `default_suspect_below` / `suspect_count` を返す（`_send_inspection_settings`）。

### dashboard_templates_settings.py

- 既存の `.status` の下に `.panel` を1つ追加した。`render_settings_html` のシグネチャは変えず、初期値は JS で `GET /inspection/settings` から取る。
- 入力欄はカメラ設定の `fields` 配列に入れていない（入れるとカメラへの適用ペイロードに混ざる）。
- 空欄は `Number('')` が 0 になって印が全部消えるので、送信前に空・非数・範囲外を弾く。

## テスト結果

| テストコマンド | 結果 |
|-------------|-----|
| `docker compose run -T --rm --no-deps -v "$PWD":/src -w /src dashboard sh -c "pip install -q pytest; pytest -q -p no:cacheprovider"` | 416 passed, 3 failed（既知の3件: `test_create_app_go2rtc_asset_proxy`、`test_dashboard_config_reads_stream_settings`、`test_generate_compose_mask_path_failure`） |
| `flake8 .`（.venv） | エラーなし |
| Playwright（コンテナで Flask アプリを起動し、ホストの playwright-core + Chromium で操作） | 下記のとおり期待どおり |

UI の確認（検査結果 3 件: coverage 0.45/suspect=1、0.6/suspect=0、NULL/error）:

| 操作 | 設定画面の現在値 | 検出一覧のバッジ数 | 「流星でないかも（未ラベル）」 |
|---|---|---|---|
| 初期（ファイルなし） | 0.5（1 件 / 1 件）、既定値 0.5 | 1 | 1 件 |
| 空欄で保存 | 保存しない（「0〜1 の数値を入力してください」） | - | - |
| 1.5 で保存 | 保存しない（同上） | - | - |
| 0.7 で保存 | 0.7（2 件 / 2 件） | 2 | 2 件 |
| 0.4 で保存 | 0.4（0 件 / 0 件） | 0 | 0 件 |

保存されたファイルは `runtime_settings/inspection.json`、権限 0644、内容 `{"suspect_below": 0.4}`。ページの JS エラーは 0 件。

OPERATIONS_GUIDE の集計 SQL（`coverage < ?` 版、`THRESHOLD = 0.5`）を確認用 DB に流し、`(0, '', 0, 1)` と `(1, '', 0, 1)` の2行が出ることを確かめた。

## 残課題・既知の制限

- 検査の進捗表示（`GET /inspection/status` の `suspect`）は、その検査を開始した時点のしきい値で数えた件数のまま。しきい値を変えても過去の進捗の件数は変わらない。
- `suspect` 列は検査した時点のしきい値の値で残るので、しきい値を変えた後は表示の印と一致しないことがある。集計は `coverage` から決め直す（OPERATIONS_GUIDE の SQL を変更済み）。
- 設定画面の件数は保存済みのしきい値での件数で、入力中の値での件数は出さない（保存すると更新される）。
- `ARCHITECTURE.md` の検査の節に残っていた「検出の時間帯は開始しない」（v3.20.0 時点の記述）は、v3.20.1 の内容に書き換えた。

## reviewerへの引き継ぎ事項

- 保存先を `runtime_settings/inspection.json` にした判断（カメラ設定と同じディレクトリに置く。上記の理由）。
- `inspect_clip` の戻り値から `suspect` を外した点（呼び出し元は `_worker` だけ）。
- `/detections_mtime` に設定ファイルの更新時刻を混ぜた点（開いたままの一覧を取り直させるため。依頼の5項目には無い追加）。
- `documents/SECURITY.md` への1行追記（依頼の文書リストには無い）。
- API は 0.01 刻みに限らず、0〜1 の任意の数値を受け付ける（刻みは画面の入力欄だけ）。
