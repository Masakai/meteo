# レビュー報告書: 検査ボタンの判定しきい値を設定画面から変更できるようにする

- 作成日: 2026-12-05
- 対象プロジェクト: meteo
- 要件トレーサビリティ: ユーザー要件（2026-12-05）「閾値を設定から修正できるようにしておいて」
- 関連実装仕様書: documents/specs/2026-12-05-inspection-threshold-setting.md
- 関連設計書: documents/designs/2026-12-04-detection-inspection-button.md（元機能）
- 関連Issue / PR: なし（未コミット）
- レビュー回数: 第1回

## レビュー対象

未コミットの差分（HEAD = 91e0114 との比較）。`documents/IP_CHANGE_GUIDE.md` と `documents/index.md` は別件のため対象外。

- dashboard.py / dashboard_inspection.py / dashboard_routes.py / dashboard_templates_settings.py / detection_store.py
- tests/test_dashboard_app.py / test_dashboard_inspection.py / test_dashboard_routes.py / test_dashboard_templates_settings.py / test_detection_store.py
- documents/API_REFERENCE.md / ARCHITECTURE.md / CONFIGURATION_GUIDE.md / DETECTION_STORE.md / OPERATIONS_GUIDE.md / SECURITY.md

実施した確認:

- コンテナでのテスト: `416 passed, 3 failed`（失敗は既知の3件 `test_create_app_go2rtc_asset_proxy`・`test_dashboard_config_reads_stream_settings`・`test_generate_compose_mask_path_failure` のみ）
- `flake8 .`（.venv）: エラーなし
- Flask テストクライアントによる実測プローブ（コンテナ内、一時ディレクトリ使用。プローブ用ファイルは削除済み）

## 合格項目

- 方針（印は保存済み `coverage` と現在のしきい値から表示時に決める）は妥当。`coverage` は検査時に保存済みで、再検査なしに印を決め直せる。`suspect` 列に依存しないので、しきい値変更後の不整合が表示に出ない。
- `get_inspection_flags` は `WHERE coverage < ?` のプレースホルダで、SQL インジェクションの余地はない。NULL（判定不能・エラー）は比較が NULL になり外れる。
- `validate_suspect_below` は bool・文字列・None・NaN・Infinity・範囲外を拒否し、読み込みと POST の両方で同じ関数を使っている。
- 保存は同一ディレクトリの `mkstemp` → `os.replace` で原子的。権限は実測で 0644、一時ファイルは残っていない（`runtime_settings/` には `inspection.json` だけ）。
- 保存先は固定で、リクエストからパスやファイル名を受け取らない。パストラバーサルの入力経路はない。
- `runtime_settings/` との同居の影響なし（コードで確認）:
    - カメラ側は `-o /output/${CAMERA_NAME}`（Dockerfile 79行〜）から `output_path.parent / "runtime_settings" / f"{safe}.json"`（detection_state.py 116行）で自分の `camera{i}.json` だけを読む。`CAMERA_NAME` は `generate_compose.py` 188行で `camera{index}` 固定なので `inspection.json` と衝突しない。
    - ダッシュボードの走査（dashboard_routes.py 377行・432行）は `runtime_settings/` に `detections.jsonl` も `manual_recordings` も無いので何も拾わない。station_reporter.py 80行も `detections.jsonl` が無いディレクトリは無視する。scripts の `merge_detection_directories.py` / `transfer_detections.py` / `import_from_other_system.py` / `rescue_orphan_detection_files.py` は `runtime_settings` を既に除外している。
    - generate_compose のマウントは dashboard・カメラとも `./detections:/output`（rw）で、新たなマウントは不要。station-reporter は ro だが読まない。
- `/detections_mtime` に設定ファイル時刻を混ぜた変更: フロントは `mtime !== last` で比較するので、ファイル削除（既定値へ戻す）で値が下がっても取り直しが起きる。`detectionRecords` の差分シグネチャ（dashboard_templates.py 3929行）に `auto_suspect` が入っているので、印だけの変化でも再描画される。
- `suspect_count.unlabeled` の条件（`deleted = 0 AND COALESCE(label,'') = ''`）は、一覧の「流星でないかも（未ラベル）」（`auto_suspect && !labeled`、`query_detections` は既定で未削除のみ）と一致する。ラベルは `detected` / `post_detected` に限定されるので `strip()` の差は実害なし。
- 設定画面の入力欄はカメラ設定の `fields` に入っておらず、カメラへの適用ペイロードに混ざらない（テストあり）。JS は `textContent` で表示しており XSS の経路はない。
- `_worker` は `start()` 時に読んだしきい値で `suspect` 列と進捗件数を決める。境界（ちょうどは付かない）のテストあり。
- 結合テスト（test_dashboard_app.py）はハンドラを差し替えず POST → `/detections` のバッジ変化を確かめており、形式的なテストではない。
- OPERATIONS_GUIDE の検証用 SQL を `coverage < ?` に改めた点は、`suspect` 列の意味の変化に追従している。

## 指摘事項

### [重大度: 中] 1. dashboard_inspection.py:104-111 桁の大きい整数で OverflowError が素通りする

`validate_suspect_below` は `float(value)` の前に `int` を通すため、JSON の 400 桁の整数（`{"suspect_below": 1000…0}`）で `OverflowError: int too large to convert to float` が出る。`OverflowError` は `ValueError` の派生ではないので、次の2経路で約束が破れる（いずれも実測）。

- `POST /inspection/settings` が 400 ではなく 500 を返す。SECURITY.md と API_REFERENCE.md の「範囲外は 400」と食い違う。保存前に例外になるので既存値は残る（実測で確認）。
- 設定ファイルにこの値が入っている場合（手で編集したとき）、`load_suspect_below` の `except (OSError, ValueError, KeyError, TypeError)` で捕まらない。`_build_detections_payload` の外側の `except Exception` に落ちて、**検出一覧が丸ごと空になる**（実測: `/detections` の total が 1 → 0）。`GET /inspection/settings` も 500。ドキュメントの「壊れている・範囲外なら既定値」と食い違う。

手編集が前提なので発生頻度は低いが、影響が「一覧が消える」なので中とする。`validate_suspect_below` で `OverflowError` を `ValueError` に変える（または `int` を `float` 化する前に範囲比較する）1か所の修正で両方の経路がふさがる。テストの `test_validate_rejects` と `test_handle_inspection_settings_post_rejects` に 400 桁の整数を加えること。

### [重大度: 低] 2. dashboard_routes.py:1156-1172 保存時の OSError と深い入れ子の JSON が 500 になる

- `save_suspect_below` の `mkdir` / `mkstemp` / `os.replace` が `OSError`（ディスク満杯・権限）を出すと捕まらず 500。画面には「保存失敗: SyntaxError…」のような JSON パース失敗の文言が出る。
- `[` を10万個並べた本文で `RecursionError` が出て 500（実測）。既存の `/detection_label` なども同じ作りで、この変更固有の問題ではない。

ローカル運用前提で状態も壊れないため低。OSError は `except` に足して 500 の JSON（`success: false`）を返すと画面の文言が正しくなる。

### [重大度: 低] 3. dashboard_inspection.py:116-125 壊れた設定ファイルで2秒ごとに WARNING が出る

`load_suspect_below` は `/detections` を組み立てるたびに呼ばれ、それは2秒ごとの監視ループ（`_detection_monitor_loop`、`DETECTION_MONITOR_INTERVAL=2.0`）からも走る。ファイルが壊れていると、1行約100バイトの警告が2秒ごと（1日約4MB）に出る。`dashboard.log` は 10MB×5 でローテートするので溢れはしないが、約2週間分で他のログが押し出される。直すなら、同じ内容（mtime）の間は1回だけ出す程度でよい。必須ではない。

### [重大度: 低] 4. dashboard_routes.py:1156 Content-Type を確かめないため、別サイトからの text/plain フォームでしきい値を変えられる

`text/plain` の本文 `{"suspect_below": 0, "x": "=1"}` で 200 になり保存された（実測）。`enctype="text/plain"` のフォームはプリフライトなしで送れるので、同じ LAN のブラウザで悪意あるページを開くとしきい値を書き換えられる。影響は表示の印だけで、削除は起きない。既存の POST 系エンドポイントも同じ作りで、ローカル運用前提の判断（既存方針）の範囲内。記録として残す。対応する場合は `Content-Type: application/json` 以外を 415/400 にする。

### [重大度: 低] 5. テストの不足（変異テストは未実行、差分の読み取りから判断）

- `count_inspection_flags` のテストに `coverage == しきい値` の行が無い。`<` を `<=` に変えても通る（`get_inspection_flags` 側は `m`=0.5 で検出できる）。
- `test_handle_detections_mtime_follows_settings_file` は「設定ファイルの方が新しい」ケースだけ。`max()` をやめて設定ファイルの時刻だけを返す変異が生き残る。DB の方が新しいケースを1つ足すとよい。
- 0644 の権限、書き込み失敗時の一時ファイル削除、指摘1の OverflowError を確かめるテストが無い（`tests/` に `st_mode` / `chmod` の確認は無い）。

### [重大度: 低] 6. 実装仕様書の「残課題」と差分が食い違っている

仕様書の残課題に「`ARCHITECTURE.md` の検査の節に『検出の時間帯は開始しない』という v3.20.0 時点の記述が残っている。今回の依頼の範囲外なので直していない」とあるが、差分では ARCHITECTURE.md 447行を「時間帯の制限はない（v3.20.1 で廃止）」に書き換えている。書き換え自体は正しい内容で、残存も無い（grep で確認）。仕様書の記述を実態に合わせること。

### [重大度: 低] 7. ドキュメントの保存先の書き方が文書で揃っていない

CONFIGURATION_GUIDE.md は `output/runtime_settings/inspection.json`（既存の `output/runtime_settings/<camera>.json` の書き方に合わせたもの）、OPERATIONS_GUIDE.md は `detections/runtime_settings/inspection.json`（コンテナ内 `/output/...`）と書いている。指す場所は同じだが、ホスト上のディレクトリ名は `detections/` なので、OPERATIONS_GUIDE の書き方の方が正確。また OPERATIONS_GUIDE の「元に戻すにはこのファイルを削除します」について、Dockerfile.dashboard に `USER` 指定が無くダッシュボードは root で動くため、Linux ホストではファイルが root 所有になる。ホストから消すには sudo か `docker exec` が要る旨を添えると親切（必須ではない）。

## セキュリティ検査結果

- パストラバーサル: 入力経路なし。保存先は `DETECTIONS_DIR/runtime_settings/inspection.json` 固定。
- XSS: 設定画面は `textContent` と `input.value` で表示。サーバ側で数値に検証済みの値しか返らない。
- コマンドインジェクション: シェル呼び出しなし。
- SQL インジェクション: プレースホルダを使用。
- 認証情報の漏洩: 該当なし。ログはしきい値の値とファイルパスのみ。
- 入力検証: bool・文字列・None・NaN・Infinity・範囲外は 400（13パターンのテストあり）。桁の大きい整数だけ 500（指摘1）。
- 原子的書き込み・権限: `mkstemp` → `chmod 0644` → `os.replace`。実測で 0644、一時ファイルの残りなし。
- CSRF: 指摘4（既存エンドポイントと同水準、ローカル運用前提）。
- 本番リリース前のレビューのため、リスク台帳への記録は不要。

## ドキュメント整合性

- API_REFERENCE（履歴・一覧・`/inspection/settings` の節・`auto_suspect`・`/detections_mtime`・`/inspection/status` の `suspect`）、ARCHITECTURE、CONFIGURATION_GUIDE、DETECTION_STORE、OPERATIONS_GUIDE、SECURITY はコードと一致している。
- `suspect` 列の意味の変化（検査時のしきい値での値、表示には使わない）は DETECTION_STORE と OPERATIONS_GUIDE に書かれており、検証用 SQL も `coverage < ?` に改められている。
- 元機能の設計書・仕様書（2026-12-04）には `WHERE suspect = 1` の記述が残るが、当時の記録なので更新不要。
- 指摘1の修正後は、SECURITY.md・API_REFERENCE.md の「範囲外は 400」がそのまま正しくなる。
- 指摘6・7 を参照。

## 総評

- 判定: **条件付き承認**（重大度「高」なし。指摘1（中）の是正とテスト追加を条件とする。指摘2〜7は推奨）
- 方針の妥当性: 表示時判定・`runtime_settings/` への保存・既定 0.5・0〜1 以外 400 はいずれも妥当。同居による副作用はコード上見当たらない。`/detections_mtime` への混入は、時間帯外・バックグラウンド停止中はポーリング自体が止まる制約付きで、その旨は OPERATIONS_GUIDE に書かれている。
- release-managerへの申し送り:
    - API_REFERENCE.md の「次版（未リリース）」見出しと、各文書の「次版から」「（次版）」を、リリースするバージョン番号に置き換えること。
    - しきい値ファイルは `scripts/transfer_detections.py` 等の移行スクリプトでは運ばれない（`runtime_settings` を除外しているため）。移行時は既定値 0.5 に戻る。

## 是正処置記録

| 指摘番号 | 指摘内容の要約 | 是正期限 | 是正担当 | 是正状況 |
|---------|-------------|---------|---------|---------|
| 1 | 桁の大きい整数で OverflowError（POST 500・手編集ファイルで一覧が空）。検証で ValueError に変換し、テストを追加 | 2026-12-08 | developer | 未対応 |
| 2 | 保存時 OSError の 500（推奨） | - | developer | 未対応 |
| 5 | count の境界・mtime の DB 側が新しいケース・権限のテスト追加（推奨） | - | developer | 未対応 |
| 6 | 実装仕様書の残課題の記述を実態に合わせる | 2026-12-08 | developer | 未対応 |

> 是正完了後、developerは対応内容をチャットで報告し、reviewerが再レビューを実施する。
> 再レビュー時は同slugで新しいレビュー報告書を作成し（`-2`）、「レビュー回数」を増やす。
